# F2 → InvoiceImport V1 · P0

30.12.2026 · [Результат P2](../src/invoice_import/README.md). Перенесено перевірки domain, validate, duplicates, chart, частини sorter і postings. Замість автокорекції amounts залишаємо помилку сум. Нижче вихідна карта P0.

[Межі залежностей](../ARCHITECTURE.md) · [Етапи](../ROADMAP.md) · [Точний перелік функцій](FUNCTIONS.md)

Рішення стосується поведінки. P2–P7 означають адаптацію на вказаному етапі, F2 — залишити в еталоні. Тестовий файл є орієнтиром для порівняння. Сценарій праворуч потрібно перевірити у V1. Покриття виконанням не вимірювали.

| Джерело | Етап | Тести F2 | Рішення та контрольний сценарій |
|---|---|---|---|
| [domain](../../../InvoiceImport/domain.py) | P2 | [test_registry](../../../InvoiceImport/tests/test_registry.py) | Перенести перевірки NIP і року. Межа року не змінює фірму |
| [amounts](../../../InvoiceImport/amounts.py) | P2 | [test_f25a](../../../InvoiceImport/tests/test_f25a.py) | Перенести розрахунок на копії. Зберегти розбіжність при округленні |
| [validate](../../../InvoiceImport/validate.py) | P2 | [test_review](../../../InvoiceImport/tests/test_review.py) | Перенести звірку сум і ставок. Різниця в грошах блокує допуск |
| [duplicates](../../../InvoiceImport/duplicates.py) | P2 | [test_sorter](../../../InvoiceImport/tests/test_sorter.py) | Перенести сигнатури. Повторний скан з іншим хешем виявлено |
| [postings](../../../InvoiceImport/postings.py) | P5 | [test_annual](../../../InvoiceImport/tests/test_annual.py) | Адаптувати Wn/Ma. Три позиції по 500 переважають одну на 1000 |
| [rules](../../../InvoiceImport/rules.py) | P5 | [test_annual](../../../InvoiceImport/tests/test_annual.py) | Відділити вибір рахунку від конфігурації. Немає рахунку → перевірка |
| [chart](../../../InvoiceImport/chart.py) | P2 | [test_annual](../../../InvoiceImport/tests/test_annual.py) | Виділити розбір плану. Зміна хешу скасовує погодження |
| [annual_fk](../../../InvoiceImport/annual_fk.py) | P3 | [test_annual](../../../InvoiceImport/tests/test_annual.py) | Замінити архівні шляхи джерелами з версією. Чужий рік відхилено |
| [fk_directory](../../../InvoiceImport/fk_directory.py) | P3 | [test_scan_folder](../../../InvoiceImport/tests/test_scan_folder.py) | Адаптувати злиття карток. Конфлікт NIP з наявним ID блокує видачу |
| [ids](../../../InvoiceImport/ids.py) | P3 | [test_registry](../../../InvoiceImport/tests/test_registry.py) | Замінити локальну резервацію. Два працівники отримують один ID |
| [legacy_ids](../../../InvoiceImport/legacy_ids.py) | P3 | [test_f25a](../../../InvoiceImport/tests/test_f25a.py) | Лише контроль відповідності. Суперечливі знімки не породжують ID |
| [profiles](../../../InvoiceImport/profiles.py) | P3 | [test_registry](../../../InvoiceImport/tests/test_registry.py) | Замінити локальні профілі. Зміна фірми ізолює дані |
| [storage](../../../InvoiceImport/storage.py) | P4 | [test_registry](../../../InvoiceImport/tests/test_registry.py) | Лише захист локальних шляхів і атомарний запис. Збій зберігає оригінал |
| [extract](../../../InvoiceImport/extract.py) | P4 | [test_readers](../../../InvoiceImport/tests/test_readers.py) | Переробити ізоляцію читачів. Тайм-аут залишає видиму помилку |
| [read_pdf](../../../InvoiceImport/read_pdf.py) | P4 | [test_readers](../../../InvoiceImport/tests/test_readers.py) | Адаптувати читання сторінок. Порожній текст передає сторінку OCR |
| [segment](../../../InvoiceImport/segment.py) | P4 | [test_readers](../../../InvoiceImport/tests/test_readers.py) | Перенести поділ. Повтор заголовка не губить продовження |
| [scan_batch](../../../InvoiceImport/scan_batch.py) | P4 | [test_scan_folder](../../../InvoiceImport/tests/test_scan_folder.py) | Розділити групування й видачу. Повтор сторінки або зміна джерела блокує TXT |
| [scan_ocr](../../../InvoiceImport/scan_ocr.py) | P4 | [test_scan_folder](../../../InvoiceImport/tests/test_scan_folder.py) | Виділити локальне читання. Змішаний PDF зберігає номери сторінок |
| [vision](../../../InvoiceImport/vision.py) | P4 | [test_review](../../../InvoiceImport/tests/test_review.py) | Переробити схему відповіді. Зайві та повторні ключі відхилено |
| [sorter](../../../InvoiceImport/sorter.py) | P4 | [test_sorter](../../../InvoiceImport/tests/test_sorter.py) | Адаптувати ролі. Чужий NIP блокує документ в обох напрямках |
| [review](../../../InvoiceImport/review.py) | P5 | [test_review](../../../InvoiceImport/tests/test_review.py) | Адаптувати повторну перевірку. Правка змінює групу дублів і журнал |
| [corrections](../../../InvoiceImport/corrections.py) | P4 | [test_corrections](../../../InvoiceImport/tests/test_corrections.py) | Лише розпізнавання коректи. Видача заблокована до V1.1 |
| [correction_amounts](../../../InvoiceImport/correction_amounts.py) | V1.1 | [test_multi_corrections](../../../InvoiceImport/tests/test_multi_corrections.py) | Відкласти арифметику корект. Зміна ставки звіряє обидва стани |
| [archive_sale](../../../InvoiceImport/archive_sale.py) | F2 | [test_archive_sale](../../../InvoiceImport/tests/test_archive_sale.py) | Залишити як приклад одного макета. Неоднозначну адресу не вгадувати |
| [read_xml](../../../InvoiceImport/read_xml.py) | F2 | [test_readers](../../../InvoiceImport/tests/test_readers.py) | Відкласти XML і KSeF. XML не отримує автоматичного допуску |
| [intake_zip](../../../InvoiceImport/intake_zip.py) | F2 | [test_readers](../../../InvoiceImport/tests/test_readers.py) | Відкласти ZIP. Архів у папці позначено без розпакування |
| [fk_contract](../../../InvoiceImport/fk_contract.py) | P7 | [test_fk](../../../InvoiceImport/tests/test_fk.py) | Перенести умови блокування. Застарілий план скасовує допуск |
| [fk_reference](../../../InvoiceImport/fk_reference.py) | P7 | [test_fk](../../../InvoiceImport/tests/test_fk.py) | Використати як довідку структури. Відсутня секція зупиняє видачу |
| [export_fk](../../../InvoiceImport/export_fk.py) | F2 | [test_batches](../../../InvoiceImport/tests/test_batches.py) | Залишити еталон TEST-1. Його TXT не можна видати як V1 |
| [verify_fk](../../../InvoiceImport/verify_fk.py) | P7 | [test_batches](../../../InvoiceImport/tests/test_batches.py) | Виділити незалежний розбір. Підміна одного ID у байтах зупиняє видачу |
| [saldeo_test](../../../InvoiceImport/saldeo_test.py) | P7 | [test_scan_folder](../../../InvoiceImport/tests/test_scan_folder.py) | Перепроєктувати за AMS. Історичний продаж виключено з нової партії |
| [batches](../../../InvoiceImport/batches.py) | P7 | [test_batches](../../../InvoiceImport/tests/test_batches.py) | Замінити журнал станами імпорту. Повтор після збою не дублює прийняте |
| [buffer_check](../../../InvoiceImport/buffer_check.py) | P7 | [test_buffer](../../../InvoiceImport/tests/test_buffer.py) | Зберегти сценарій розбіжності. Імітація не підтверджує імпорт |
| [acceptance](../../../InvoiceImport/acceptance.py) | F2 | [test_acceptance](../../../InvoiceImport/tests/test_acceptance.py) | Перенести лише сценарії. Зміна даних скасовує погодження |
| [cli](../../../InvoiceImport/cli.py) | F2 | [test_sorter](../../../InvoiceImport/tests/test_sorter.py) | Відкласти CLI. Перевірити відсутність запису при попередньому перегляді |
| [window](../../../InvoiceImport/window.py) | P6 | [test_acceptance](../../../InvoiceImport/tests/test_acceptance.py) | Замінити Tkinter. Перемикання фірми очищає попередній огляд |
| [scan_window](../../../InvoiceImport/scan_window.py) | P6 | [test_scan_folder](../../../InvoiceImport/tests/test_scan_folder.py) | Переписати огляд. Після правки видно джерело та новий результат |
| [Start-OCR.cmd](../../../InvoiceImport/Start-OCR.cmd) | F2 | test_acceptance як орієнтир | Старий запуск window --ocr залишити. P9 перевірити запуск без Studio |

## Тести й окремі інструменти

Спочатку виділити синтетичні фабрики з test_readers, test_sorter, test_registry, test_annual і test_batches. Замінити імпорти InvoiceImport, файлові шляхи, процеси й моделі. Два TXT у tests/fixtures залишити в F2. Для P7 створити незалежні синтетичні приклади.

| Набір | Методи | Рішення |
|---|---:|---|
| [test_acceptance](../../../InvoiceImport/tests/test_acceptance.py) | 5 | Адаптувати за модулями таблиці |
| [test_annual](../../../InvoiceImport/tests/test_annual.py) | 25 | Адаптувати за модулями таблиці |
| [test_archive_sale](../../../InvoiceImport/tests/test_archive_sale.py) | 3 | Адаптувати за модулями таблиці |
| [test_batches](../../../InvoiceImport/tests/test_batches.py) | 14 | Адаптувати за модулями таблиці |
| [test_buffer](../../../InvoiceImport/tests/test_buffer.py) | 2 | Адаптувати за модулями таблиці |
| [test_corrections](../../../InvoiceImport/tests/test_corrections.py) | 5 | Адаптувати за модулями таблиці |
| [test_f25a](../../../InvoiceImport/tests/test_f25a.py) | 8 | Адаптувати за модулями таблиці |
| [test_fk](../../../InvoiceImport/tests/test_fk.py) | 11 | Адаптувати за модулями таблиці |
| [test_multi_corrections](../../../InvoiceImport/tests/test_multi_corrections.py) | 9 | Адаптувати за модулями таблиці |
| [test_readers](../../../InvoiceImport/tests/test_readers.py) | 11 | Адаптувати за модулями таблиці |
| [test_registry](../../../InvoiceImport/tests/test_registry.py) | 16 | Адаптувати за модулями таблиці |
| [test_review](../../../InvoiceImport/tests/test_review.py) | 20 | Адаптувати за модулями таблиці |
| [test_scan_folder](../../../InvoiceImport/tests/test_scan_folder.py) | 18 | Адаптувати за модулями таблиці |
| [test_sorter](../../../InvoiceImport/tests/test_sorter.py) | 15 | Адаптувати за модулями таблиці |
| [archive_corrections](../../../InvoiceImport/tests/archive_corrections.py) | — | Залишити в F2. Окремий інструмент, виключити зі стандартного прогону |
| [archive_fk](../../../InvoiceImport/tests/archive_fk.py) | — | Залишити в F2. Окремий інструмент, виключити зі стандартного прогону |
| [archive_sales](../../../InvoiceImport/tests/archive_sales.py) | — | Залишити в F2. Окремий інструмент, виключити зі стандартного прогону |
| [archive_zip](../../../InvoiceImport/tests/archive_zip.py) | — | Залишити в F2. Окремий інструмент, виключити зі стандартного прогону |
| [scan_compare](../../../InvoiceImport/tests/scan_compare.py) | — | Залишити в F2. Окремий інструмент, виключити зі стандартного прогону |
| [vision_compare](../../../InvoiceImport/tests/vision_compare.py) | — | Залишити в F2. Окремий інструмент, виключити зі стандартного прогону |
