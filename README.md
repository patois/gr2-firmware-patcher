# GR-2 Firmware Patcher

Inspect a GR-2 update and build a separate copy with an optional launcher boot hook. The patcher runs on your computer. You supply the original firmware.

[Download the patcher](https://github.com/patois/gr2-firmware-patcher/releases) · [Read the full guide](README.txt) · [Launcher interface](LAUNCHER_INTERFACE.txt)

Unofficial community software. Read the guide before using a modified update. Tasty Chips does not support this project.

## Inspect and patch

These terminal captures use the synthetic test archive. The first command shows the model and startup checks used to assess the input.

[![Firmware checker showing the GR-2 model and startup checks for a synthetic archive](docs/screenshots/inspect.png)](docs/screenshots/inspect.png)

The patcher writes a separate ZIP and a JSON report. The report distinguishes archive checks from installation and boot testing.

[![Patcher output and selected JSON checks, including hardware verification marked false](docs/screenshots/report.png)](docs/screenshots/report.png)

<details>
<summary>Command-line options</summary>

[![Command help for the input archive, output directory and comparison file](docs/screenshots/options.png)](docs/screenshots/options.png)

</details>
