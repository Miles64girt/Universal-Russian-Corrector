# Удаление

## Штатное удаление

1. «Параметры Windows → Приложения → Установленные приложения».
2. Найдите **Universal Russian Corrector** → **Удалить**.
3. Ответьте на вопрос об удалении настроек:
   - **Да** — папка `%APPDATA%\UniversalRussianCorrector` удаляется;
   - **Нет** — настройки остаются для будущей установки.

Удаление не требует прав администратора.

## Что удаляется установщиком

- файлы программы: `%LOCALAPPDATA%\Universal Russian Corrector`;
- ярлыки в меню «Пуск» и на рабочем столе;
- запись автозапуска
  `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\UniversalRussianCorrector`;
- запущенный процесс приложения (`taskkill`);
- папка `docs` внутри программы.

## Что остаётся

- `%APPDATA%\UniversalRussianCorrector\settings.json` и журналы — только если
  при удалении выбрано «Нет»;
- Java-процесс LanguageTool завершается вместе с приложением через Job Object;
  если Windows не успела закрыть его, `taskkill` установщика завершит
  приложение, а JVM завершается вместе с ним.

## Ручная чистка (если установщик недоступен)

```powershell
Stop-Process -Name UniversalRussianCorrector -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force "$env:LOCALAPPDATA\Universal Russian Corrector"
Remove-Item -Recurse -Force "$env:APPDATA\UniversalRussianCorrector"
Remove-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" `
  -Name UniversalRussianCorrector -ErrorAction SilentlyContinue
```

Не удаляйте `%APPDATA%\UniversalRussianCorrector`, если настройки ещё нужны.
