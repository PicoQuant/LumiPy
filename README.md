[![DOI](https://zenodo.org/badge/1137416081.svg)](https://doi.org/10.5281/zenodo.22764087)

# LumiPy

LumiPy is a Python interface for controlling and acquiring data from PicoQuant's Luminosa microscope systems. This library provides a high-level API to interact with various components of the Luminosa system, including confocal imaging, point scanning, and data online analyses. 
The Python interface allows for feedback adaptive workflows for smart microscopy and for connecting open source software projects to the microscope.

There are two ways to use it:

- **With an AI agent (easiest start):** install the LumiPyMCP extension for Claude Desktop and control Luminosa in plain language. See the [quick start](#quick-start-control-luminosa-with-claude) below.
- **With your own Python scripts:** see [Installation for Python scripting](#installation-for-python-scripting) and [Getting Started](#getting-started).

## Quick start: control Luminosa with Claude

LumiPyMCP lets an AI agent access a Luminosa system via Python scripting. The agent can answer questions about the system, write and run measurement scripts, and automate workflows directly in the measurement environment. The whole conversation and all generated code are logged.

> **Warning:** LumiPyMCP is experimental and runs AI-generated code on the microscope PC, including code that controls lasers and scanners. Read the [Disclaimer](MCPTool/Disclaimer.md) before use.

All steps are done on the Luminosa PC (Windows):

1. **Install uv.** Open PowerShell and run:
   ```powershell
   winget install --id=astral-sh.uv -e
   ```
2. **Install [Claude Desktop](https://claude.ai/download)** and log in.
3. **Install the extension.** Download `LumiPyMCP-<version>.mcpb` from the [latest release](https://github.com/PicoQuant/LumiPy/releases/latest). In Claude Desktop, open **Settings → Desktop app**, click **Manage** next to **Extensions**, then **Advanced settings → Install Extension…** and select the file.
4. **Ask Claude to connect.** Start the Luminosa software, then type in a new chat:
   ```text
   Connect to my Luminosa.
   ```
   Claude shows the code of the remote server script `lumipy_rce_server.py`. Paste it into a new script in Luminosa's **PyEdit** and run it. Keep it running for the whole session.
5. **Start working.** For example:
   ```text
   Which Luminosa system am I connected to, and which lasers does it have?
   ```

Every step is explained in detail, with troubleshooting, in the [LumiPyMCP README](MCPTool/README.md#quick-start-claude-desktop-on-the-luminosa-pc-recommended). Other AI clients are covered there too: [Claude Code](MCPTool/README.md#alternatively-with-claude-code) and [Codex](MCPTool/README.md#alternatively-with-codex-openai) (one command each), [VS Code](MCPTool/README.md#alternatively-with-vs-code-github-copilot), browser chatbots and LM Studio.

## Features

- Control of Luminosa microscope hardware at high and low level. Move actuators (mirrors, filter wheels, etc.)
- Define ROIs and positions in a “global” coordinate system
- Set measurement parameters for image and point measurements
- Start & Stop measurements
- Access online results
- Visualization tools
- Use the Python environment of your choice
  - A small built-in Python 3.13 Environment
  - Any Python installation recognized by Windows as Python Environment
- Use the editor of your choice
  - Small integrated Python editor
  - Any modern external Python editor    






## Installation for Python scripting

1. Ensure you have Python 3.9 or later installed
2. Install LumiPy and its dependencies:
   ```bash
   pip install PicoQuant-LumiPy
   ```
   This gives you `pqlumi`, `pqdc`, `pqcam`, `pqharp`, `pqscan`, `pqtool` and `numpy`, so `import pqlumi` / `from pqlumi import measurement` work the same as when developing directly on Luminosa's built-in Python environment (useful when developing remotely without hardware). Add the `mcp` extra (`pip install "PicoQuant-LumiPy[mcp]"`) if you also want the `lumipy_mcp_server` module / `picoquant-lumipy-mcp` command (see [LumiPy on Windows with uv](docs/Windows_uv.md#4-lumipymcp-with-uv); the Claude Desktop extension described in [MCPTool](MCPTool/README.md) does not need it).

   Alternatively, install just `numpy` and copy the `libs/` folder into your project path (e.g. when running inside Luminosa's integrated Python editor, which already has these modules available):
   ```bash
   pip install numpy
   ```

   Prefer [uv](https://docs.astral.sh/uv/)? See [LumiPy on Windows with uv](docs/Windows_uv.md) for a step-by-step guide.

## Getting Started

### Basic Usage

```python
# Import the measurement instance
from pqlumi import measurement
import pqtool

# Set up scan parameters
measurement.img_conf.stop_on_num_frames = True
measurement.img_conf.num_frames = 1

# Start an image measurement
measurement.start_meas('image')
print('Measurement started')

# Check measurement status
while measurement.meas_status():
    elapsed = measurement.get_elapsed_meas_time()
    print(f"Measurement running: {elapsed:.1f} seconds")
    pqtool.gui_sleep(500)
print('Measurement stopped')

# Access live analysis data
analysis_names = measurement.get_analysis_names()
for name in analysis_names:
    print(f"Available analysis: {name}")
```

**Note:**

When using Luminosas integrated Python editor on a real system, all necessary PQ libraries can be imported directly (as shown above).

If you want to develop on a remote PC without HW you need to make sure that the libraries can be found (e.g. by including the path to the libs/ directory; copying the libs to your project path; etc.)

## Examples

The `demos/` directory contains various example scripts demonstrating different functionalities:

- `Demo_pqlumi_*.py` - Basic Luminosa operations
- `Demo_pqdc_*.py` - Device control examples
- `Demo_pqharp.py` - TCSPC control examples
- `Demo_pqharp_CountMeter.py` - A simple countmeter chart
- `Demo_pqharp_LevelScan.py` - A script for scanning the trigger level of an input channel
- `Demo_pqcam.py` - Camera control examples
- `Demo_pqscan.py` - Scanner control examples
- `UC_*.py` - Use case examples (FRAP, FCS, etc.)
  

## Main Modules and Classes

- `pqlumi.py` - Main interface for Luminosa control
  - `Measurement` - Main class for controlling measurements
  - `ImgConf` - Configuration class for image scanning
  - `PointConf` - Configuration class for point scanning
- `pqtool.py` - Helper functions for plotting, logging, etc.
- `pqdc.py` - Device control module (all devices except cameras, TCSPC (Harp) & scanner)
- `pqcam.py` - Camera control module
- `pqharp.py` - Time-correlated single photon counting (TCSPC) module
- `pqscan.py` - Scanner control module

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Support

Currently, support is handled exclusively via github Issues/Discussions.

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## Disclaimer

**Use LumiPy at your own risk. We are not responsible for any damages or losses resulting from the use of this software.**

## Impressions
- Blog Article: https://www.picoquant.com/science/controlling-a-microscope-with-ai-claude-meets-luminosa/?gf_page_34=1
- Example Application note about optimized and robust FCS measurements on zero mode waveguides  https://www.picoquant.com/science/fcs-with-zero-mode-waveguides/
- Example Video for an adaptive workflow for FCS in microparticles: https://www.youtube.com/watch?v=vx7hwaazC3c
- <img src="Example_LumipyFCS.png" alt="Example_LumiPy_FCS" style="height: 312px; width:512px;"/>
- <img src="Icon.png" alt="LumiPy logo" style="height: 256px; width:256px;"/>
- <img src="Example_Screenshot_ConnectingNapari.jpg" alt="Example_Screenshot_ConnectingNapari" style="height: 312px; width:512px;"/>

