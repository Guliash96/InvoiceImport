# Межі V1 і залежності F2

1.1.5 · Через різні макети regions.py зіставляє координати Gemini та OCR. До 4 окремих читань фрагментів без підказки. Неоднозначні поля залишаються на перевірку.

01.01.2027 · [InvoiceImport 1.1.4](docs/REVIEW.md) · segment.plan → invoice-ai v5 → перевірка послідовності → intake.scan_folder → quick.recognize → OCR → синхронізація та підготовка. segments.json і alerts.json зберігаються у сеансі. Експорт за кнопкою перевіряє актуальні ревізії.

01.01.2027 · [InvoiceImport 1.1.3](docs/UPDATES.md) · start.py запускає тимчасовий Updater.exe (.NET Framework), який перевіряє підпис і частини пакета, чекає виходу програми й запускає Inno Setup.

InvoiceImport 1.1.1 · quick.recognize → sync.synchronize → quick.approve_saved → shared.automatic_choice → approve_invoice. Ревізії готових документів у сеансі. quick.export_ready → повторне читання черги й CSV → shared.export → issue_batch.

[InvoiceImport 1.1](docs/CLOUD.md) · Companies → Auth → Queue → management. Права з private.permissions і призначень фірм у RLS та RPC. Review → invoice-ai → Vault і серверний журнал витрат → Gemini. OCR, робочі PDF, DPAPI та TXT локальні. XlsxWriter для Excel.

[InvoiceImport](docs/REVIEW.md) · intake групує сторінки, проформи лишаються локально. Queue, Edit та Booking використовують pdf_ui для перевірки хешу й перегляду. Спільна тема PySide6 у theme.py використовує два локальні SVG.

[InvoiceImport P8.4–P8.6](docs/P86.md) · Review та sync зберігають ревізію і стан передачі в review-РІК.json. Queue читає дані фірми через Client, Booking звіряє проводки через shared і P5. approve_test резервує ID, issue_test фіксує маніфест після незалежної перевірки локального TXT. Demo працює в пам’яті.

[Supabase](docs/CLOUD.md) · Auth → REST/RPC → PostgreSQL з RLS. Персональний фільтр відділено від доступу, щоб приховування не змінювало повноваження.

[P8.2](docs/P82.md) · details_pdf → Review.document → trade.signals → перевірка P5 та TXT.

[P8.1](docs/P81.md) · delivery_ui → fk_cards → delivery → txt_writer і незалежний txt_verify. Вибір картотеки та карти ID лише для читання.

[P7](docs/P7.md) · delivery_ui → delivery → txt_writer → незалежний txt_verify за файлами з диска. Партія публікується цілком після звірки. Результат зберігається окремо.

P6 · details_pdf → таблиці позицій і VAT → P5. reference.py окремо читає PDF з повними кодами й картотеку TXT для демонстрації. Приклади не потрапляють у postings.

[P6](docs/P6.md) · PySide6 → review.Review → P4 та P5. Окремий платний виклик invoice_pdf після підтвердження. Локальні журнал і звіт. Для статистики опціональний реєстр P3.

[P5](docs/P5.md) · rules.propose перевіряє структурований документ через P2, картку, історію й план. Резервування P3 окреме. P4 не дає повної таблиці позицій.

P4 · gemini.benchmark → recheck.verify_page → Tesseract TSV та один обмежений повтор для спірного поля через спільний журнал attempts. scan_folder не звертається до API.

[P4](docs/P4.md) · intake.py використовує PyMuPDF і Tesseract pol+eng. gemini.py окремо перевіряє вісім полів через HTTPS. Ядро P2 не залежить від цих модулів.

[P3](docs/P3.md) · registry.py залежить від ядра P2 й sqlite3. Ядро не імпортує реєстр. SQLite перевіряє атомарність на одному ПК. Після відновлення потрібна звірка з FK, бо копія може не містити останніх резервів. Матриця прав стенда попередня.

Реалізовано [ядро P2](src/invoice_import/README.md) у пам’яті. Серверна частина запланована.

[P1](docs/P1.md) · пропозиція для P3–P4 — спільний резерв витрат на двох ПК, контроль регіону й відновлення БД. Інтеграцій ще немає.

Цільова схема. Windows-клієнт зберігає оригінали на ПК, пов’язує сторінки з документом, передає мінімально потрібні дані через серверний шлюз після дозволу. Спільний сервіс контролює доступ, резервує документи й ID у межах фірми та зберігає структуровану історію. Провайдери й UI ще не вибрані.

| Межа | Залежність у F2 | Дія |
|---|---|---|
| Ядро | domain, amounts, validate, duplicates використовують стандартну бібліотеку та внутрішні модулі, validate також залежить від correction_amounts | Виділити перевірки звичайних документів. Для postings усунути транзитивний доступ через chart і rules до профілів та файлів |
| PDF | pymupdf у chart, read_pdf, intake_zip і scan_ocr. Додатковий pdfplumber у scan_ocr | Подавати ядру текст і координати. Відмову читача відображати окремо |
| Скан | Pillow, Tesseract pol+eng через STUDIO_TESSERACT, PATH або Program Files. extract.isolated запускає дочірній Python | Ізолювати процеси, ліміти часу та повтори. Не прив’язуватися до Studio |
| Модель | scan_ocr.visual читає маніфест і файли Ollama, запускає llama-mtmd-cli. vision.consult перевіряє відповідь підміни | Залишити Qwen у F2. Для шлюзу потрібні нова схема, облік вартості та контроль неповних відповідей |
| Архіви | annual_fk використовує UnRAR за фіксованим шляхом і zipfile. read_xml потребує lxml | Не робити їх передумовами запуску V1 |
| UI | window → acceptance → tests, scan_window → Tkinter і Pillow | Винести фабрики в тести. Інтерфейс викликає сценарії без прямого запису TXT |
| Конкурентність | storage.locked через msvcrt або fcntl, локальні журнали ids та batches | P3 перевірити атомарність на двох клієнтах та повтор після втрати відповіді |

## Два контракти TXT

1. batches → fk_contract → export_fk.render → verify_fk.verify. TEST-1 перевіряє тестові профілі та чернетки.
2. scan_batch.generate → saldeo_test.build → render і verify → verify_fk.parse з f210=True. F210_TEST_ONLY, CP1250 і CRLF. У document лише PLN та одна ставка 23% або ZW. Розпізнавання інших ставок у scan_ocr не дає допуску. generate відсікає REPLAY_ONLY.

P7 перечитує записані байти незалежно від генератора. Звіряє фірму, кількість, правки, картки, ID, ставки й проводки. Розбіжність блокує видачу. Створення файла й підтвердження імпорту окремі. При невідомому результаті потрібна звірка. Сумісність AMS і версію FK перевірити в P8.

[Імпорти за модулями](docs/FUNCTIONS.md). Наявність пакетів, версії та працездатність середовища не перевіряли.
