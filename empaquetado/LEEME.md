# Reactive distillation simulator — desktop application (test version)

Offline test version for 64-bit Windows 10/11. It opens **its own window**, not the browser. It needs no Python, Node or
internet connection.

## Use

1. Copy the whole `SimuladorDR` folder wherever you want. Do not move the `.exe` out of its folder: it needs
   `_internal\`, `web\` and `node\`.
2. Double-click `SimuladorDR.exe`. The first start takes about 20 s (Windows and the antivirus check the libraries); a
   waiting screen is shown.
3. If Windows shows "Windows protected your PC" (the program is not signed): "More info" → "Run anyway".

## Demo 0.2 models

The `models\` folder holds two equipment models deduced from the fundamental laws:

| File | What it shows |
|---|---|
| `flash-drum.rage-model.json` | Heated ethanol–water flash drum with matter, energy and outlet momentum; the vapour phase appears during the run |
| `continuous-reactor.rage-model.json` | Continuous jacketed reactor with kinetics |

1. In the model library, press **Import model** and choose a file.
2. Follow the workspaces **Model → Transform → Solve → Results**. A solve can take several minutes.

To run it from a USB drive, copy the whole folder and start `SimuladorDR.exe` from there. It needs the Windows WebView2
component, included in Windows 11 and updated Windows 10. Models are stored on the computer where the application runs
(`%LOCALAPPDATA%`), not on the drive; use **Export model** to take one with you.

## Where the data are kept

- Models and preferences: `%LOCALAPPDATA%\SimuladorDR\webview`. They are separate from those of the development
  browser; deleting that folder deletes them.
- Logs: `%LOCALAPPDATA%\SimuladorDR\logs` (`simulador.log`, `frontend.log`, `salida.log`).

## Ports

It listens only on this computer (127.0.0.1): **3317** (interface) and **8317** (engine). The development servers use
other ports (3000, 8000, 8004), so both can run together. If 3317 or 8317 is taken (another copy is open), the
application says so instead of changing port, because the saved models depend on it.

## Windowless check

`SimuladorDR.exe --prueba` starts the engine and the interface and checks the capabilities, several pages, an
ethanol–water T–xy diagram, ice at −10 °C and the compilation of the files in `models\`. It writes the result to
`logs\prueba.txt` and exits (code 0 if everything answers). `--prueba-demostracion` also solves those models.

## Contents

The repository code at build time (`VERSION.txt` names the commit): the FastAPI backend (`backend.main`, with all of
`core/`), the compiled Next frontend with the API at `http://127.0.0.1:8317`, and a `node.exe` that serves it.
Unfinished features are as in development; the published capabilities state what is supported.

## Rebuild

From the repository root, in PowerShell:

```
powershell -ExecutionPolicy Bypass -File empaquetado\construir.ps1
```

It creates `%USERPROFILE%\Desktop\SimuladorDR_build` (environment and frontend copy, outside the repository) and leaves the
application in `%USERPROFILE%\Desktop\SimuladorDR`. `-SoloEmpaquetar` reuses the environment and the web build.
