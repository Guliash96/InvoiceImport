# Регресії P2–P8.6

01.01.2027 · test_recheck охоплює підпис KSeF, строк платежу, пропуск дати й суперечливі дати. Цього разу запускали лише реальні фактури.

01.01.2027 · Оновлено test_core, test_rules і test_batch114 для підсумків VAT, вибору рахунку без сум позицій і пріоритету дати, підтвердженої OCR. Ці синтетичні перевірки не запускали. [Результати на реальних сканах](../docs/REVIEW.md).

[Версія 1.0](test_release.py) · лише нові тести через build/venv/Scripts/python.exe -B tests/test_release.py за PYTHONPATH=src. Окремо [перевірка інсталятора](../packaging/Verify.ps1).

127/127 локально. [Спільний режим](test_shared.py) · тепер 20 тестів, зокрема відбір файлів, контроль запису й порівняння з реєстром.

[Спільна обробка P8.4–P8.6](test_shared.py) · 18 тестів. [Приймання PDF](test_intake.py) · 10 тестів. Загалом 125/125. Два клієнти з підмінами, конфлікти, фізособа, рахунки, пошкодження TXT, відновлення, Qt offscreen. [Серверний SQL з відкатом](../supabase/check_shared.sql) окремо.

[P8.1](../docs/P81.md) · 88/88. 21 тест видачі та 8 тестів приймання PDF. Нові перевірки обох напрямів залічок, власника картотеки, NIP, дубля, зміни файлів і зв’язків AMS.

[P7](test_delivery.py) · 14/14, разом 80/80. Тимчасові партії TEST-P7, Qt offscreen, без FK.

[P6 з позиціями](test_review.py) · 12/12, разом 66/66. Кома, схема відповіді, заповнення таблиць та окремий тестовий план.

[P6](test_review.py) · 9/9, разом 63/63. PySide6 offscreen, Gemini підмінено.

[P5](test_rules.py) · 15/15, разом 54/54 без мережі.

[Повтор за фрагментами](test_recheck.py) 4/4. Разом 39/39 без мережі.

30.12.2026 · [P4](test_intake.py) 7/7, разом 35/35. Потрібні PyMuPDF і Tesseract pol+eng. Нижче локальна команда без API. [Окрема перевірка Gemini](../docs/P4.md).

30.12.2026 · [P3](test_registry.py) 8/8, разом 28/28. Тимчасові SQLite й копії видаляються після тестів. Два потоки через окремі підключення отримали один документ і один ID при повторі та два документи з одним ID контрагента для різних номерів.

30.12.2026 · [test_core.py](test_core.py) · 20/20 на Python 3.12.10. Адаптовано синтетичні приклади з test_registry, test_sorter, test_review та test_annual F2. Додано баланс, точність сум і конфлікт округлень. Серед вибраних перевірок регресій не виявлено. Порівняння з повним запуском F2 не проводили.

PowerShell з кореня Projects/InvoiceImport

```powershell
python -I -B -X utf8 -c "import sys,unittest; sys.path.insert(0,'src'); suite=unittest.defaultTestLoader.discover('tests'); result=unittest.TextTestRunner().run(suite); assert not any(m.split('.')[0] in ('InvoiceImport','tkinter','PIL','lxml') for m in sys.modules); sys.exit(not result.wasSuccessful() or not result.testsRun)"
```

[Перелік перевірок ядра](../src/invoice_import/README.md)
