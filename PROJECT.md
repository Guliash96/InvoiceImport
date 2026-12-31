# InvoiceImport V1.1

[InvoiceImport 1.1](docs/REVIEW.md) · [Setup.exe](dist/InvoiceImport-Setup.exe) · спільна черга й TXT, [адміністрування та аналітика](src/invoice_import/management.py), [Gemini й права](docs/CLOUD.md), [збірка](Build.ps1).

[Доступи й БД](docs/CLOUD.md) · [Перевірка інсталятора](packaging/Verify.ps1)

[P8.2](docs/P82.md) · валюта, країни, VAT ID, товари й послуги.

[P8.1](docs/P81.md) · тестовий формат AMS, картотеки й залічки.

[P7](docs/P7.md) · тестові TXT, незалежна звірка й частковий імпорт.

[P6](docs/P6.md) · [Review.cmd](Review.cmd) · інтерфейс PL/UA, перевірка та звіт.

[P5](docs/P5.md) · чернетки проводок і перевірка винятків.

[P4](docs/P4.md) · локальний поділ PDF, Tesseract та Gemini з повторною перевіркою фрагментів.

[P3](docs/P3.md) · локальний реєстр SQLite для тестів. [88 синтетичних тестів](tests/README.md).

[P1](docs/P1.md) · [план порівняння](docs/BENCHMARK.md) · тарифи, обробка даних, кошторис і ризики.

Внутрішня Windows-програма для двох працівників. Бухгалтер вибирає фірму, період і локальну папку, перевіряє винятки, вручну імпортує звірений TXT у Symfonia FK та позначає результат для кожного документа.

[Стан](STATUS.md) · [Черга](ROADMAP.md) · [Правила](AGENTS.md) · [Архітектура](ARCHITECTURE.md) · [Рішення](DECISIONS.md) · [Журнал](CHANGELOG.md)

[Вимоги V1](../../docs/fvz/INVOICEIMPORT-V1.md) · [Карта перенесення](docs/REUSE.md) · [Функції й залежності](docs/FUNCTIONS.md). Посилання на еталон і повний план працюють у W:/AI.

Реалізовано [ядро P2](src/invoice_import/README.md) · [команда запуску тестів](tests/README.md). Інтерфейс PySide6 доступний через інсталятор.
