---
type: Device
title: Target phone
description: The physical phone the apps are developed and tested for - a Fairphone 6 with Phosh on postmarketOS (Nura) - and the generic 360x720 design target.
tags: [device, hardware, target]
status: stable
generated: { by: claude-code/2.1.326, at: 2026-12-01T12:00:00Z }
verified: { by: claude-code/2.1.326, at: 2026-12-01T12:00:00Z }
sources:
  - id: phone
    resource: read-only commands on the phone, 2026-12-01
---

# Summary

All apps target a phone running [Phosh](phosh.md) with a logical
resolution of **360×720 px**, touch input and an **aarch64** CPU. The
owner's phone is a Fairphone 6; its values below were read on the phone
by an agent on 2026-12-01[^phone]. Its logical size (372×828) is a little
larger than the design target, so keep designing against 360×720.

# Hardware

| Property                | Value                         |
|-------------------------|-------------------------------|
| Model                   | Fairphone 6 (Gen. 6)          |
| SoC / CPU architecture  | Snapdragon 7s Gen 3 (SM7635, `qcom,milos`) / aarch64 |
| RAM                     | 8 GB (7.1 GiB usable)         |
| Physical resolution     | 1116×2484, 120 Hz             |
| Display scale           | 3                             |
| Logical resolution      | 372×828 (design target 360×720) |
| Input                   | Touch, on-screen keyboard     |

# Software

| Property            | Value |
|---------------------|-------|
| OS / distribution   | postmarketOS edge (Nura image), musl, systemd |
| Kernel              | Linux 7.3.0 |
| Phosh version       | 0.59.0 (package `99990.59.0-r1`) |
| phoc version        | 0.59.0 |
| libadwaita (host)   | 1.10.0 |
| Flatpak version     | 1.18.6 |

# How to collect the values

Run on the phone again after a system update and update the tables:

```sh
cat /etc/os-release
uname -rm
flatpak --version
# Debian/Mobian/PureOS: dpkg -l phosh phoc libadwaita-1-0
# postmarketOS/Alpine:  apk info -v phosh phoc libadwaita
wlr-randr            # physical mode and scale of the built-in display
```

Then update `generated` and `verified`. Never paste serial numbers, IMEI
or other identifiers.

[^phone]: `/etc/os-release`, `uname -rm`, `/proc/meminfo`, `/proc/device-tree/model` and `compatible`, `/sys/devices/soc0`, `apk list -I phosh phoc libadwaita`, `flatpak --version` and `wlr-randr`, run read-only on the phone on 2026-12-01.
