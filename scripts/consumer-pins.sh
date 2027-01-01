# shellcheck shell=bash
# Part of check-consumers.sh (sourced): a toolkit tree as a throwaway
# repository, and an app's toolkit pins pointed at it
# (docs/consumer-check.md).

identity=(-c user.name=check-consumers -c user.email=check-consumers@localhost
  -c commit.gpgsign=false -c core.hooksPath=/dev/null)

# snapshot_of ROOT FOLDER [REF]: FOLDER becomes a repository with one
# commit: the toolkit in ROOT at REF, or without REF the files Git tracks
# or would add, as they are now. Prints the commit.
snapshot_of() {
  local root=$1 folder=$2 ref=${3:-}
  # "cd", not "tar -C": tar reads a backslash in the folder's name.
  git init -q "$folder"
  if [[ -n $ref ]]; then
    git -C "$root" archive "$ref" | (cd "$folder" && tar -xf -)
  else
    (cd "$root" && git ls-files -co --exclude-standard -z |
      while IFS= read -r -d '' file; do
        if [[ -e $file || -L $file ]]; then printf '%s\0' "$file"; fi
      done | tar --null --no-recursion -T - -cf -) | (cd "$folder" && tar -xf -)
  fi
  git -C "$folder" add -A
  git -C "$folder" "${identity[@]}" commit -q --allow-empty \
    -m "The toolkit under test${ref:+ at $ref}"
  git -C "$folder" rev-parse HEAD
}

# repin APP OLD NEW: writes NEW wherever the app's files name the commit
# OLD it pinned (workflows, docs): apps test that all their pins are one.
repin() {
  local app=$1 old=$2 new=$3 status=0
  [[ $old =~ ^[0-9a-f]{40}$ ]] || return 0
  # Status 1 is "no file names it"; anything above is Git's own error.
  git -C "$app" grep -qF "$old" || status=$?
  [[ $status -le 1 ]] || return "$status"
  [[ $status -eq 0 ]] || return 0
  # -z: without it Git quotes a name that is not plain ASCII.
  git -C "$app" grep -lzF "$old" | (cd "$app" && xargs -0 sed -i "s/$old/$new/g")
}

# toolkit_submodules APP: the "submodule.<name>.url" keys of the
# submodules whose address names phosh-toolkit.
toolkit_submodules() {
  local keys status=0
  [[ -f $1/.gitmodules ]] || return 0
  # Status 1 is "none"; anything above is Git's own error.
  keys=$(git -C "$1" config -f .gitmodules --get-regexp '^submodule\..*\.url$' \
    'phosh-toolkit') || status=$?
  [[ $status -le 1 ]] || return "$status"
  [[ -z $keys ]] || cut -d' ' -f1 <<<"$keys"
}

# toolkit_manifests APP: the manifests at the top of the app that have a
# phosh-toolkit module.
toolkit_manifests() {
  local manifest
  for manifest in "$1"/*.yml "$1"/*.yaml "$1"/*.json; do
    if [[ -f $manifest ]] && grep -q -- '- name: phosh-toolkit' "$manifest"; then
      echo "$manifest"
    fi
  done
}

# toolkit_pins APP: the ways the app pins the toolkit that are known
# here, one per line; nothing when there is none.
toolkit_pins() {
  toolkit_submodules "$1"
  toolkit_manifests "$1"
}

# use_toolkit APP SNAPSHOT COMMIT: points the app's pins at the commit of
# the snapshot. Call it outside any condition: each step has to work.
use_toolkit() {
  local app=$1 snapshot=$2 commit=$3 keys key name path manifest old address
  keys=$(toolkit_submodules "$app")
  while read -r key; do
    [[ -n $key ]] || continue
    name=${key#submodule.}
    name=${name%.url}
    path=$(git -C "$app" config -f .gitmodules "submodule.$name.path")
    old=$(git -C "$app" rev-parse -q --verify ":$path" || true)
    git -C "$app" submodule --quiet init "$path"
    git -C "$app" config "submodule.$name.url" "$snapshot"
    git -C "$app" update-index --cacheinfo "160000,$commit,$path"
    git -C "$app" -c protocol.file.allow=always submodule --quiet update "$path"
    repin "$app" "$old" "$commit"
  done <<<"$keys"
  # The folder's name as sed's replacement text.
  address=$(printf '%s' "$snapshot" | sed 's/[&|\\]/\\&/g')
  while read -r manifest; do
    old=$(sed -n '/- name: phosh-toolkit/,/commit:/s/^ *commit: *//p' "$manifest")
    sed -i "/- name: phosh-toolkit/,/commit:/{
      s|^\( *url: *\).*|\1$address|
      s|^\( *commit: *\).*|\1$commit|
    }" "$manifest"
    repin "$app" "$old" "$commit"
  done < <(toolkit_manifests "$app")
}

# toolkit_of APP: the toolkit an app's check fetched, the folder with
# lib/phosh_toolkit; nothing when there is none.
toolkit_of() {
  local folder
  for folder in "$1/.phosh-toolkit" "$1"/*/; do
    if [[ -d $folder/lib/phosh_toolkit ]]; then
      echo "${folder%/}"
      return
    fi
  done
}
