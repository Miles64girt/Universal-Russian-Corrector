# Third-party notices

Universal Russian Corrector is free and local. It would not exist without the
following open-source components. Their licenses apply to their respective
files; the MIT license in `LICENSE` applies to the original code of this
project.

## LanguageTool 6.6

- Project: https://languagetool.org/ and https://github.com/languagetool-org/languagetool
- Version bundled: 6.6 (build 2025-03-27)
- License: GNU Lesser General Public License 2.1 or later (LGPL-2.1-or-later),
  with third-party components under their own licenses.
- The bundled `languagetool-server.jar`, `libs/`, `org/` and other
  distribution files are shipped unmodified. The full license text and the
  third-party license directory are included in
  `THIRD_PARTY_LICENSES/LanguageTool-COPYING.txt` and
  `THIRD_PARTY_LICENSES/LanguageTool-third-party/`.
- Source code for the LGPL component: https://github.com/languagetool-org/languagetool/tree/v6.6
  (or the exact source archive corresponding to the bundled version).
- LanguageTool runs as a separate local Java process on `127.0.0.1`. It is not
  linked into the proprietary parts of this application in a way that prevents
  replacement of the library.

## Eclipse Temurin OpenJDK 17 runtime (jlink image)

- Project: https://adoptium.net/
- License: GPL-2.0-only with the Classpath Exception (GPLv2+CE), plus the
  licenses of bundled components.
- The legal notices shipped by the runtime are in
  `THIRD_PARTY_LICENSES/Temurin-JRE-legal/`.
- The runtime is used only to execute the local LanguageTool server.

## PySide6 / Qt 6

- Project: https://www.qt.io/qt-for-python
- License: LGPL-3.0-only, GPL-2.0-only or GPL-3.0-only, as selected by the
  distributor. This application uses the LGPL option and dynamically links
  the Qt libraries bundled by PyInstaller. The Qt libraries are replaceable
  with a compatible build; the application's Python UI code is separate.
- Full LGPL-3.0 text: `THIRD_PARTY_LICENSES/LGPL-3.0.txt`.
- Qt license information: https://www.qt.io/licensing/open-source-lgpl-obligations
- Qt source: https://download.qt.io/official_releases/qt/

## uiautomation (Python-UIAutomation-for-Windows)

- Project: https://github.com/yinkaisheng/Python-UIAutomation-for-Windows
- License: Apache License 2.0 (full text in
  `THIRD_PARTY_LICENSES/Apache-2.0.txt` and
  `THIRD_PARTY_LICENSES/uiautomation-LICENSE.txt`).
- Used for UI Automation access to the focused text field.

## comtypes

- Project: https://github.com/enthought/comtypes
- License: MIT (`THIRD_PARTY_LICENSES/comtypes-LICENSE.txt`).
- Used as the COM bridge for UI Automation.

## pymorphy3 and pymorphy3-dicts-ru

- Project: https://github.com/no-plagiarism/pymorphy3
- License: MIT (`THIRD_PARTY_LICENSES/pymorphy3-LICENSE.txt`), dictionary data
  under the licenses listed by the project.
- Used for conservative Russian grammar agreement checks.
- `dawg2-python` (MIT) is a dependency.

## Russian word-frequency data

- Derived from `wordfreq` 3.1.1 (https://github.com/rspeer/wordfreq), used
  locally to rank spelling suggestions. `wordfreq` is Apache-2.0
  (`THIRD_PARTY_LICENSES/wordfreq-LICENSE.txt`); its data is compiled from
  corpora including Wikipedia, OpenSubtitles, OPUS and other sources with
  attribution requirements. The derived file
  `resources/ru_frequency.tsv.gz` is included for local ranking only.
- This data is not transmitted and is not used to train or improve any online
  service.

## Inno Setup (build-time installer compiler)

- Project: https://jrsoftware.org/isinfo.php
- Inno Setup is used only to build the Windows installer. Its own license and
  source are available from the project.

## Application icon

- The icon and UI glyphs were created for this project. They are distributed
  under the same MIT license as the original code.
