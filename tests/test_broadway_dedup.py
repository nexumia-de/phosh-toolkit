import random
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import broadway_dedup as bd  # noqa: E402

COLOR = [0, 0, 0, 0, 0]


def color(node):
    return [bd.COLOR, node, *COLOR]


def texture(node, texture_id):
    return [bd.TEXTURE, node, 0, 0, 0, 0, texture_id]


def container(node, *children):
    return [bd.CONTAINER, node, len(children)] + [word for child in children for word in child]


def reuse(node):
    return [bd.REUSE, node]


def request(kind, *words, serial=1):
    body = struct.pack(f"={len(words)}I", *words)
    return bd.HEADER.pack(bd.HEADER.size + len(body), serial, kind) + body


def test_frame_without_repeats_is_untouched():
    surface = bd.Surface()
    first = container(1, color(2), color(3))
    assert surface.rewrite(first) is first
    second = container(4, reuse(2), reuse(3))
    assert surface.rewrite(second) is second


def test_second_reuse_becomes_a_copy_with_a_new_id():
    surface = bd.Surface()
    surface.rewrite(container(1, color(2)))
    out = surface.rewrite(container(3, reuse(2), reuse(2)))
    assert out == container(3, reuse(2), color(bd.FIRST_COPY_ID))
    # The next frame may reuse the same node twice again: the daemon has
    # two of it now.
    out = surface.rewrite(container(4, reuse(2), reuse(2)))
    assert out == container(4, reuse(2), reuse(bd.FIRST_COPY_ID))


def test_reuse_of_a_node_below_a_reused_node_becomes_a_copy():
    surface = bd.Surface()
    surface.rewrite(container(1, container(2, color(3)), color(4)))
    out = surface.rewrite(container(5, reuse(2), reuse(3)))
    assert out == container(5, reuse(2), color(bd.FIRST_COPY_ID))


def test_node_above_an_already_reused_node_is_taken_apart():
    """#272: Semita's chip shows the icon (3) of a button in the bottom bar
    (2) and is drawn before the bar."""
    surface = bd.Surface()
    surface.rewrite(container(1, container(2, color(3), color(4))))
    out = surface.rewrite(container(5, container(6, reuse(3)), reuse(2)))
    bar, icon = bd.FIRST_COPY_ID, bd.FIRST_COPY_ID + 1
    assert out == container(5, container(6, reuse(3)), container(bar, color(icon), reuse(4)))
    # The renderer still calls the bar 2.
    out = surface.rewrite(container(7, reuse(6), reuse(2)))
    assert out == container(7, reuse(6), reuse(bar))


def test_original_is_known_after_only_its_copy_was_shown():
    surface = bd.Surface()
    surface.rewrite(container(1, color(2)))
    surface.rewrite(container(3, container(4, reuse(2)), container(5, reuse(2))))
    out = surface.rewrite(container(6, reuse(5)))
    assert out == container(6, reuse(5))
    out = surface.rewrite(container(7, container(8, reuse(2))))
    assert out == container(7, container(8, reuse(bd.FIRST_COPY_ID)))


def test_node_drawn_twice_in_its_first_frame_keeps_its_last_id():
    """The renderer gives such a node two ids and remembers the last one,
    also when the next frame shows it only where it has the first."""
    surface = bd.Surface()
    surface.rewrite(container(1, container(2, texture(3, 8)), container(4, texture(5, 9))))
    surface.rewrite(container(6, reuse(2)))
    assert surface.textures == {8, 9}
    out = surface.rewrite(container(7, container(8, reuse(5))))
    assert out == container(7, container(8, texture(bd.FIRST_COPY_ID, 9)))


def test_copy_includes_children():
    surface = bd.Surface()
    surface.rewrite(container(1, container(2, color(3))))
    out = surface.rewrite(container(4, reuse(2), reuse(2)))
    first = bd.FIRST_COPY_ID
    assert out == container(4, reuse(2), container(first, color(first + 1)))


def test_requests_are_split_and_resized():
    requests = bd.Requests()
    flush = request(1)
    first = request(bd.REQUEST_SET_NODES, 7, *container(1, color(2)))
    stream = flush + first
    assert requests.feed(stream[:5]) == b""
    assert requests.feed(stream[5:]) == stream
    out = requests.feed(request(bd.REQUEST_SET_NODES, 7, *container(3, reuse(2), reuse(2)), serial=2))
    assert out == request(bd.REQUEST_SET_NODES, 7,
                          *container(3, reuse(2), color(bd.FIRST_COPY_ID)), serial=2)
    assert requests.copies() == 1


def test_texture_release_waits_while_a_node_can_be_copied():
    requests = bd.Requests()
    release = request(bd.REQUEST_RELEASE_TEXTURE, 9, serial=2)
    requests.feed(request(bd.REQUEST_SET_NODES, 7, *container(1, texture(2, 9))))
    assert requests.feed(release) == b""
    unused = request(bd.REQUEST_RELEASE_TEXTURE, 8, serial=3)
    assert requests.feed(unused) == unused
    frame = request(bd.REQUEST_SET_NODES, 7, *container(3, color(4)), serial=4)
    assert requests.feed(frame) == frame + request(bd.REQUEST_RELEASE_TEXTURE, 9, serial=4)


def test_unknown_node_type_forwards_unchanged():
    requests = bd.Requests()
    odd = request(bd.REQUEST_SET_NODES, 7, 99, 1)
    assert requests.feed(odd) == odd
    later = request(bd.REQUEST_SET_NODES, 7, *container(3, reuse(2), reuse(2)))
    assert requests.feed(later) == later


class Renderer:
    """GTK's side: gsk/broadway/gskbroadwayrenderer.c, add_new_node() and
    collect_reused_node(). A node is a tuple (name, children) and is the
    same node when it is the same object; a leaf is a texture made for the
    frame that sends it and released after it."""

    def __init__(self):
        self.last, self.next_id, self.next_texture = {}, 0, 0

    def frame(self, root):
        """The requests for one frame; the size of a leaf is its name."""
        self.lookup, self.used = {}, []
        frame = request(bd.REQUEST_SET_NODES, 7, *self._add(root))
        self.last = self.lookup
        return frame + b"".join(request(bd.REQUEST_RELEASE_TEXTURE, used) for used in self.used)

    def _add(self, node):
        name, children = node
        if known := self.last.get(id(node)):
            self._collect(node)
            return reuse(known)
        self.next_id += 1
        number = self.lookup[id(node)] = self.next_id
        if not children:
            self.next_texture += 1
            self.used.append(self.next_texture)
            return [bd.TEXTURE, number, name, 0, 0, 0, self.next_texture]
        return container(number, *[self._add(child) for child in children])

    def _collect(self, node):
        if known := self.last.get(id(node)):
            self.lookup[id(node)] = known
        for child in node[1]:
            self._collect(child)


class Daemon:
    """gtk4-broadwayd's side: decode_nodes() in broadway-server.c and
    append_node_ops() in broadway-output.c, with their assertions."""

    def __init__(self):
        self.nodes, self.released = {}, set()

    def receive(self, stream):
        while stream:
            size, _serial, kind = bd.HEADER.unpack_from(stream)
            words = struct.unpack_from(f"={(size - bd.HEADER.size) // 4}I", stream, bd.HEADER.size)
            stream = stream[size:]
            if kind == bd.REQUEST_RELEASE_TEXTURE:
                self.released.add(words[0])
            else:
                self.tree, self.consumed = {}, set()
                end, root = self._decode(words, 1)
                assert end == len(words)
                self.nodes = self.tree
        return self._picture(root)

    def _decode(self, words, pos):
        kind, number = words[pos:pos + 2]
        if kind == bd.REUSE:
            assert number in self.nodes, "decode_nodes: node != NULL"
            self._consume(number)
            return pos + 2, number
        assert number not in self.nodes and number not in self.tree
        if kind == bd.TEXTURE:
            assert words[pos + 6] not in self.released, "texture is gone"
            self.tree[number] = (words[pos + 2], ())
            return pos + 7, number
        children, end = [], pos + 3
        for _ in range(words[pos + 2]):
            end, child = self._decode(words, end)
            children.append(child)
        self.tree[number] = (None, tuple(children))
        return end, number

    def _consume(self, number):
        assert number not in self.consumed, "append_node_ops: !reused_node->consumed"
        self.consumed.add(number)
        self.tree[number] = self.nodes[number]
        for child in self.nodes[number][1]:
            self._consume(child)

    def _picture(self, number):
        name, children = self.tree[number]
        return [self._picture(child) for child in children] if children else name


def picture(node):
    name, children = node
    return [picture(child) for child in children] if children else name


@pytest.mark.parametrize("seed", range(200))
def test_daemon_shows_every_frame_of_shared_nodes(seed):
    """Frames built from new nodes and nodes of earlier frames, each of
    them at several places."""
    choose = random.Random(seed)
    requests, renderer, daemon = bd.Requests(), Renderer(), Daemon()
    nodes = [(name, ()) for name in range(1, 6)]
    for _ in range(12):
        for _ in range(choose.randrange(4)):
            nodes.append((0, tuple(choose.choices(nodes[-9:], k=choose.randint(1, 3)))))
        root = (0, tuple(choose.choices(nodes[-9:], k=choose.randint(1, 4))))
        assert daemon.receive(requests.feed(renderer.frame(root))) == picture(root)
    assert not requests.broken
