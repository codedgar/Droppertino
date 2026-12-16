# OWL plain monitor mode

`owl-plain-monitor-fallback.patch` lets [OWL](https://github.com/seemoo-lab/owl) run on Wi-Fi cards without active monitor mode, such as rtw89. OWL tries active monitor mode first. When the driver refuses it, OWL logs a warning and continues in plain monitor mode.

Plain monitor mode doesn't acknowledge frames, so pair it with the hidden access point in [contrib/linux](../linux). The access point makes the card acknowledge frames in hardware.

## Build

```sh
git clone https://github.com/seemoo-lab/owl.git && cd owl
git apply /path/to/droppertino/contrib/owl/owl-plain-monitor-fallback.patch
git submodule update --init
mkdir build && cd build && cmake .. && make
```

OWL uses the GPLv3 license.
