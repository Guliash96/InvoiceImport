# Функції F2

[Карта рішень і контрольні сценарії](REUSE.md). Усі def, включно з методами та вкладеними функціями. Номер після назви — рядок джерела. У колонці тестів наведено перший явний виклик через імпорт у тілі test_*. Для решти вказано запланований тест за сценарієм модуля. Перевіряти результат або відмову на синтетичному вході через найближчу публічну функцію. Для відкладеного коду це умова повернення до перенесення. Пошук не відстежує об’єкти, непрямі виклики або виконання підмін.

## domain

[domain](../../../InvoiceImport/domain.py) · [test_registry](../../../InvoiceImport/tests/test_registry.py) · Перенести перевірки NIP і року. Межа року не змінює фірму

Імпорти — datetime, hashlib, json, re, uuid

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `fk_text` · 12 | P2 | [test_batches.test_polish_txt](../../../InvoiceImport/tests/test_batches.py) |
| `require` · 17 | P2 | план · `test_domain_require` |
| `encode` · 22 | P2 | [test_acceptance.test_person_reference](../../../InvoiceImport/tests/test_acceptance.py) |
| `digest` · 27 | P2 | [test_acceptance.test_correction](../../../InvoiceImport/tests/test_acceptance.py) |
| `nip` · 31 | P2 | план · `test_domain_nip` |
| `uuid_key` · 39 | P2 | план · `test_domain_uuid_key` |
| `year_bounds` · 44 | P2 | план · `test_domain_year_bounds` |

## amounts

[amounts](../../../InvoiceImport/amounts.py) · [test_f25a](../../../InvoiceImport/tests/test_f25a.py) · Перенести розрахунок на копії. Зберегти розбіжність при округленні

Імпорти — .domain, decimal, re

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `normalized` · 7 | P2 | [test_f25a.test_rounding](../../../InvoiceImport/tests/test_f25a.py) |
| `_derive` · 13 | P2 | план · `test_amounts__derive` |
| `_derive.adjust` · 16 | P2 | план · `test_amounts__derive_adjust` |

## validate

[validate](../../../InvoiceImport/validate.py) · [test_review](../../../InvoiceImport/tests/test_review.py) · Перенести звірку сум і ставок. Різниця в грошах блокує допуск

Імпорти — .correction_amounts, collections, datetime, decimal, re

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `amount` · 15 | P2 | план · `test_validate_amount` |
| `totals` · 21 | P2 | план · `test_validate_totals` |
| `breakdown` · 28 | P2 | план · `test_validate_breakdown` |
| `check` · 48 | P2 | [test_corrections.test_prior_year](../../../InvoiceImport/tests/test_corrections.py) |
| `reconcile` · 121 | P2 | план · `test_validate_reconcile` |

## duplicates

[duplicates](../../../InvoiceImport/duplicates.py) · [test_sorter](../../../InvoiceImport/tests/test_sorter.py) · Перенести сигнатури. Повторний скан з іншим хешем виявлено

Імпорти — .domain, .validate, datetime, itertools

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `identity` · 9 | P2 | план · `test_duplicates_identity` |
| `signature` · 21 | P2 | план · `test_duplicates_signature` |
| `compare` · 48 | P2 | план · `test_duplicates_compare` |
| `groups` · 84 | P2 | план · `test_duplicates_groups` |

## postings

[postings](../../../InvoiceImport/postings.py) · [test_annual](../../../InvoiceImport/tests/test_annual.py) · Адаптувати Wn/Ma. Три позиції по 500 переважають одну на 1000

Імпорти — .amounts, .chart, .domain, .rules, decimal, re

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `money` · 12 | P5 | план · `test_postings_money` |
| `preview` · 18 | P5 | [test_annual.test_two_firms](../../../InvoiceImport/tests/test_annual.py) |
| `recheck` · 72 | P5 | [test_annual.test_replacement](../../../InvoiceImport/tests/test_annual.py) |

## rules

[rules](../../../InvoiceImport/rules.py) · [test_annual](../../../InvoiceImport/tests/test_annual.py) · Відділити вибір рахунку від конфігурації. Немає рахунку → перевірка

Імпорти — .chart, .domain, .fk_contract, .profiles, .storage, json

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `label` · 13 | P5 | план · `test_rules_label` |
| `scope` · 17 | P5 | план · `test_rules_scope` |
| `account` · 28 | P5 | план · `test_rules_account` |
| `validate` · 53 | P5 | план · `test_rules_validate` |
| `select` · 81 | P5 | план · `test_rules_select` |
| `version_path` · 94 | P5 | [test_annual.test_integrity](../../../InvoiceImport/tests/test_annual.py) |
| `load` · 99 | P5 | план · `test_rules_load` |
| `configure` · 108 | P5 | [test_annual.test_two_firms](../../../InvoiceImport/tests/test_annual.py) |
| `configure.apply` · 111 | P5 | план · `test_rules_configure_apply` |

## chart

[chart](../../../InvoiceImport/chart.py) · [test_annual](../../../InvoiceImport/tests/test_annual.py) · Виділити розбір плану. Зміна хешу скасовує погодження

Імпорти — .domain, .profiles, .storage, hashlib, json, pathlib, pymupdf, re, tempfile

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `annual` · 16 | P2 | [test_annual.test_integrity](../../../InvoiceImport/tests/test_annual.py) |
| `extract` · 23 | P2 | план · `test_chart_extract` |
| `parse` · 38 | P2 | план · `test_chart_parse` |
| `candidates` · 87 | P2 | план · `test_chart_candidates` |
| `active_path` · 93 | P2 | план · `test_chart_active_path` |
| `current` · 97 | P2 | [test_annual.test_integrity](../../../InvoiceImport/tests/test_annual.py) |
| `publish` · 116 | P2 | план · `test_chart_publish` |
| `difference` · 120 | P2 | план · `test_chart_difference` |
| `difference.index` · 121 | P2 | план · `test_chart_difference_index` |
| `inspect` · 128 | P2 | [test_annual.test_two_firms](../../../InvoiceImport/tests/test_annual.py) |
| `inspect.apply` · 136 | P2 | план · `test_chart_inspect_apply` |

## annual_fk

[annual_fk](../../../InvoiceImport/annual_fk.py) · [test_annual](../../../InvoiceImport/tests/test_annual.py) · Замінити архівні шляхи джерелами з версією. Чужий рік відхилено

Імпорти — .chart, .domain, .fk_reference, .legacy_ids, .storage, collections, hashlib, pathlib, re, subprocess, zipfile

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `scope` · 17 | P3 | план · `test_annual_fk_scope` |
| `plan` · 25 | P3 | план · `test_annual_fk_plan` |
| `cumulative` · 69 | P3 | план · `test_annual_fk_cumulative` |
| `load` · 80 | P3 | план · `test_annual_fk_load` |
| `available_format` · 102 | P3 | [test_annual.test_skip_tax_and_reserved_numbers](../../../InvoiceImport/tests/test_annual.py) |
| `counter_state` · 109 | P3 | [test_annual.test_reservation_and_stale_preview](../../../InvoiceImport/tests/test_annual.py) |
| `validate_counters` · 118 | P3 | [test_annual.test_merge_and_collisions](../../../InvoiceImport/tests/test_annual.py) |
| `fk_position` · 136 | P3 | план · `test_annual_fk_fk_position` |
| `party_id` · 142 | P3 | [test_annual.test_buffer_id_is_not_tax_or_fk_number](../../../InvoiceImport/tests/test_annual.py) |
| `history` · 184 | P3 | план · `test_annual_fk_history` |

## fk_directory

[fk_directory](../../../InvoiceImport/fk_directory.py) · [test_scan_folder](../../../InvoiceImport/tests/test_scan_folder.py) · Адаптувати злиття карток. Конфлікт NIP з наявним ID блокує видачу

Імпорти — .annual_fk, .domain, .legacy_ids, .storage, collections, hashlib, pathlib, re

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `normalized` · 11 | P3 | план · `test_fk_directory_normalized` |
| `compact` · 15 | P3 | план · `test_fk_directory_compact` |
| `parse` · 19 | P3 | план · `test_fk_directory_parse` |
| `parse.field` · 23 | P3 | план · `test_fk_directory_parse_field` |
| `merge` · 51 | P3 | [test_annual.test_merge_and_collisions](../../../InvoiceImport/tests/test_annual.py) |
| `initialize` · 113 | P3 | план · `test_fk_directory_initialize` |

## ids

[ids](../../../InvoiceImport/ids.py) · [test_registry](../../../InvoiceImport/tests/test_registry.py) · Замінити локальну резервацію. Два працівники отримують один ID

Імпорти — .domain, .profiles, .storage, copy, pathlib, re, uuid

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `identity` · 12 | P3 | план · `test_ids_identity` |
| `validate` · 37 | P3 | план · `test_ids_validate` |
| `journal` · 61 | P3 | план · `test_ids_journal` |
| `load` · 67 | P3 | план · `test_ids_load` |
| `check` · 78 | P3 | [test_registry.test_isolation](../../../InvoiceImport/tests/test_registry.py) |
| `reserve` · 90 | P3 | [test_registry.test_isolation](../../../InvoiceImport/tests/test_registry.py) |
| `reserve.commit` · 97 | P3 | план · `test_ids_reserve_commit` |

## legacy_ids

[legacy_ids](../../../InvoiceImport/legacy_ids.py) · [test_f25a](../../../InvoiceImport/tests/test_f25a.py) · Лише контроль відповідності. Суперечливі знімки не породжують ID

Імпорти — .domain, collections, copy, hashlib, json, re, uuid

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `decode` · 15 | P3 | [test_f25a.test_source](../../../InvoiceImport/tests/test_f25a.py) |
| `decode.unique` · 16 | P3 | план · `test_legacy_ids_decode_unique` |
| `ams` · 27 | P3 | [test_f25a.test_limits_and_counters](../../../InvoiceImport/tests/test_f25a.py) |
| `owner` · 36 | P3 | [test_f25a.test_source](../../../InvoiceImport/tests/test_f25a.py) |
| `strong` · 46 | P3 | план · `test_legacy_ids_strong` |
| `Trial.__init__` · 61 | P3 | план · `test_legacy_ids_Trial___init__` |
| `Trial.simulate` · 135 | P3 | план · `test_legacy_ids_Trial_simulate` |
| `Trial.allocate` · 148 | P3 | план · `test_legacy_ids_Trial_allocate` |
| `Trial._allocate` · 152 | P3 | план · `test_legacy_ids_Trial__allocate` |
| `Trial.rollback` · 161 | P3 | план · `test_legacy_ids_Trial_rollback` |
| `snapshot` · 178 | P3 | план · `test_legacy_ids_snapshot` |
| `rehearse` · 186 | P3 | план · `test_legacy_ids_rehearse` |

## profiles

[profiles](../../../InvoiceImport/profiles.py) · [test_registry](../../../InvoiceImport/tests/test_registry.py) · Замінити локальні профілі. Зміна фірми ізолює дані

Імпорти — .domain, .storage, pathlib, re, tempfile, uuid

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `folder` · 11 | P3 | [test_f25a.test_mixed_and_tamper](../../../InvoiceImport/tests/test_f25a.py) |
| `profile` · 15 | P3 | [test_f25a.test_mixed_and_tamper](../../../InvoiceImport/tests/test_f25a.py) |
| `profiles` · 28 | P3 | [test_registry.test_year_rename_roles](../../../InvoiceImport/tests/test_registry.py) |
| `directories` · 37 | P3 | план · `test_profiles_directories` |
| `make_layout` · 43 | P3 | план · `test_profiles_make_layout` |
| `create` · 48 | P3 | [test_annual.test_two_firms](../../../InvoiceImport/tests/test_annual.py) |
| `create.register` · 54 | P3 | план · `test_profiles_create_register` |
| `update` · 80 | P3 | [test_batches.test_stale_approval](../../../InvoiceImport/tests/test_batches.py) |
| `update.change` · 83 | P3 | план · `test_profiles_update_change` |
| `batch_paths` · 113 | P3 | [test_registry.test_calendar](../../../InvoiceImport/tests/test_registry.py) |

## storage

[storage](../../../InvoiceImport/storage.py) · [test_registry](../../../InvoiceImport/tests/test_registry.py) · Лише захист локальних шляхів і атомарний запис. Збій зберігає оригінал

Імпорти — .domain, contextlib, fcntl, json, msvcrt, os, pathlib, stat, tempfile

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `safe` · 12 | P4 | [test_registry.test_escape](../../../InvoiceImport/tests/test_registry.py) |
| `locked` · 28 | F2 · локальне | [test_registry.test_lock_revision](../../../InvoiceImport/tests/test_registry.py) |
| `atomic` · 44 | P4 | план · `test_storage_atomic` |
| `read` · 63 | P4 | [test_registry.test_isolation](../../../InvoiceImport/tests/test_registry.py) |
| `write` · 73 | P4 | план · `test_storage_write` |

## extract

[extract](../../../InvoiceImport/extract.py) · [test_readers](../../../InvoiceImport/tests/test_readers.py) · Переробити ізоляцію читачів. Тайм-аут залишає видиму помилку

Імпорти — .extract, .intake_zip, .read_pdf, .read_xml, .scan_ocr, .validate, datetime, json, pathlib, re, subprocess, sys

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `record` · 20 | P4 | план · `test_extract_record` |
| `put` · 24 | P4 | план · `test_extract_put` |
| `decode` · 57 | P4 | план · `test_extract_decode` |
| `isolated` · 73 | P4 | [test_scan_folder.test_bad_image](../../../InvoiceImport/tests/test_scan_folder.py) |
| `main` · 98 | P4 | план · `test_extract_main` |

## read_pdf

[read_pdf](../../../InvoiceImport/read_pdf.py) · [test_readers](../../../InvoiceImport/tests/test_readers.py) · Адаптувати читання сторінок. Порожній текст передає сторінку OCR

Імпорти — .corrections, .extract, .segment, pymupdf

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `pages` · 11 | P4 | план · `test_read_pdf_pages` |
| `read` · 47 | P4 | [test_multi_corrections.test_real_pdf_pipeline](../../../InvoiceImport/tests/test_multi_corrections.py) |

## segment

[segment](../../../InvoiceImport/segment.py) · [test_readers](../../../InvoiceImport/tests/test_readers.py) · Перенести поділ. Повтор заголовка не губить продовження

Імпорти — .extract, .validate, re

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `party_line` · 20 | P4 | план · `test_segment_party_line` |
| `party_line.save` · 21 | P4 | план · `test_segment_party_line_save` |
| `buyer_block` · 68 | P4 | [test_f25a.test_any_order](../../../InvoiceImport/tests/test_f25a.py) |
| `blocks` · 92 | P4 | план · `test_segment_blocks` |
| `fields` · 107 | P4 | план · `test_segment_fields` |
| `segment` · 172 | P4 | план · `test_segment_segment` |

## scan_batch

[scan_batch](../../../InvoiceImport/scan_batch.py) · [test_scan_folder](../../../InvoiceImport/tests/test_scan_folder.py) · Розділити групування й видачу. Повтор сторінки або зміна джерела блокує TXT

Імпорти — .domain, .extract, .saldeo_test, .scan_ocr, .storage, .validate, base64, datetime, hashlib, pathlib, re

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `read` · 18 | P4 | план · `test_scan_batch_read` |
| `direction` · 25 | P4 | план · `test_scan_batch_direction` |
| `differences` · 35 | P4 | план · `test_scan_batch_differences` |
| `combine` · 40 | P4 | [test_scan_folder.test_continuation](../../../InvoiceImport/tests/test_scan_folder.py) |
| `can_join` · 82 | P4 | [test_scan_folder.test_continuation](../../../InvoiceImport/tests/test_scan_folder.py) |
| `check_page` · 93 | P4 | [test_scan_folder.test_incomplete_35b_retry](../../../InvoiceImport/tests/test_scan_folder.py) |
| `scan_folder` · 106 | P4 | [test_scan_folder.test_native_second_page_and_image](../../../InvoiceImport/tests/test_scan_folder.py) |
| `route` · 174 | P4 | план · `test_scan_batch_route` |
| `identity` · 180 | P4 | план · `test_scan_batch_identity` |
| `visual_status` · 188 | P4 | [test_scan_folder.test_independent_comparison](../../../InvoiceImport/tests/test_scan_folder.py) |
| `unresolved` · 206 | P4 | план · `test_scan_batch_unresolved` |
| `document` · 219 | P5 | [test_scan_folder.test_stop_conflicts](../../../InvoiceImport/tests/test_scan_folder.py) |
| `generate` · 267 | P7 | [test_scan_folder.test_recheck_and_duplicates](../../../InvoiceImport/tests/test_scan_folder.py) |

## scan_ocr

[scan_ocr](../../../InvoiceImport/scan_ocr.py) · [test_scan_folder](../../../InvoiceImport/tests/test_scan_folder.py) · Виділити локальне читання. Змішаний PDF зберігає номери сторінок

Імпорти — .domain, .extract, .intake_zip, .segment, .storage, .validate, .vision, PIL, base64, datetime, io, json, os, pathlib, pdfplumber, pymupdf, re, shutil, subprocess, tempfile

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `inputs` · 21 | P4 | [test_scan_folder.test_native_second_page_and_image](../../../InvoiceImport/tests/test_scan_folder.py) |
| `page_image` · 34 | P4 | план · `test_scan_ocr_page_image` |
| `png` · 64 | P4 | план · `test_scan_ocr_png` |
| `read_lines` · 70 | P4 | план · `test_scan_ocr_read_lines` |
| `candidate` · 98 | P4 | план · `test_scan_ocr_candidate` |
| `checks` · 123 | P4 | план · `test_scan_ocr_checks` |
| `pdf_lines` · 152 | P4 | план · `test_scan_ocr_pdf_lines` |
| `plumber_lines` · 163 | P4 | план · `test_scan_ocr_plumber_lines` |
| `layout` · 173 | P4 | план · `test_scan_ocr_layout` |
| `layout.anchors` · 178 | P4 | план · `test_scan_ocr_layout_anchors` |
| `layout.assign` · 180 | P4 | план · `test_scan_ocr_layout_assign` |
| `item_values` · 243 | P4 | [test_scan_folder.test_position_columns](../../../InvoiceImport/tests/test_scan_folder.py) |
| `read_fields` · 279 | P4 | план · `test_scan_ocr_read_fields` |
| `read_fields.unique` · 284 | P4 | план · `test_scan_ocr_read_fields_unique` |
| `equivalent` · 334 | P4 | план · `test_scan_ocr_equivalent` |
| `structured` · 350 | P4 | план · `test_scan_ocr_structured` |
| `document_fields` · 359 | P4 | план · `test_scan_ocr_document_fields` |
| `scan` · 380 | P4 | план · `test_scan_ocr_scan` |
| `scan.add` · 393 | P4 | план · `test_scan_ocr_scan_add` |
| `issue_iso` · 458 | P4 | план · `test_scan_ocr_issue_iso` |
| `model_fields` · 468 | P4 | [test_scan_folder.test_explicit_pln_suffix](../../../InvoiceImport/tests/test_scan_folder.py) |
| `visual` · 488 | F2 · Qwen | план · `test_scan_ocr_visual` |
| `visual.blob` · 496 | F2 · Qwen | план · `test_scan_ocr_visual_blob` |

## vision

[vision](../../../InvoiceImport/vision.py) · [test_review](../../../InvoiceImport/tests/test_review.py) · Переробити схему відповіді. Зайві та повторні ключі відхилено

Імпорти — .domain, .validate, json

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `unique` · 20 | P4 | план · `test_vision_unique` |
| `safe_text` · 26 | P4 | план · `test_vision_safe_text` |
| `consult` · 31 | P4 | [test_review.test_strict_stub](../../../InvoiceImport/tests/test_review.py) |

## sorter

[sorter](../../../InvoiceImport/sorter.py) · [test_sorter](../../../InvoiceImport/tests/test_sorter.py) · Адаптувати ролі. Чужий NIP блокує документ в обох напрямках

Імпорти — .amounts, .chart, .domain, .duplicates, .extract, .ids, .profiles, .review, .rules, .storage, .validate, collections, decimal, hashlib, json, re

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `classify` · 31 | P4 | план · `test_sorter_classify` |
| `unique_fields` · 71 | P4 | план · `test_sorter_unique_fields` |
| `merge_evidence` · 77 | P4 | план · `test_sorter_merge_evidence` |
| `inputs` · 85 | P4 | план · `test_sorter_inputs` |
| `scan` · 136 | P4 | [test_buffer.test_service_examples](../../../InvoiceImport/tests/test_buffer.py) |
| `prepare` · 145 | P4 | план · `test_sorter_prepare` |
| `evaluate` · 171 | P4 | план · `test_sorter_evaluate` |
| `recheck` · 262 | P4 | [test_sorter.test_switch](../../../InvoiceImport/tests/test_sorter.py) |

## review

[review](../../../InvoiceImport/review.py) · [test_review](../../../InvoiceImport/tests/test_review.py) · Адаптувати повторну перевірку. Правка змінює групу дублів і журнал

Імпорти — .domain, .sorter, .validate, .vision, copy

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `fragments` · 12 | P5 | план · `test_review_fragments` |
| `target` · 35 | P5 | [test_review.test_vision_advisory](../../../InvoiceImport/tests/test_review.py) |
| `inspect` · 43 | P5 | план · `test_review_inspect` |
| `Session.__init__` · 62 | P5 | план · `test_review_Session___init__` |
| `Session.correct` · 74 | P5 | план · `test_review_Session_correct` |
| `Session.recheck` · 103 | P5 | план · `test_review_Session_recheck` |

## corrections

[corrections](../../../InvoiceImport/corrections.py) · [test_corrections](../../../InvoiceImport/tests/test_corrections.py) · Лише розпізнавання коректи. Видача заблокована до V1.1

Імпорти — .archive_sale, .correction_amounts, .domain, .validate, datetime, decimal, re

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `rate` · 10 | P4 | план · `test_corrections_rate` |
| `triple` · 18 | P4 | план · `test_corrections_triple` |
| `quantity` · 23 | P4 | план · `test_corrections_quantity` |
| `state` · 28 | P4 | план · `test_corrections_state` |
| `finish` · 37 | P4 | план · `test_corrections_finish` |
| `read` · 47 | P4 | [test_corrections.test_prior_year](../../../InvoiceImport/tests/test_corrections.py) |
| `read.single` · 87 | P4 | план · `test_corrections_read_single` |
| `pdf_text` · 101 | P4 | план · `test_corrections_pdf_text` |
| `page_record` · 105 | P4 | план · `test_corrections_page_record` |
| `ksef_delta` · 151 | P4 | [test_corrections.test_negative_delta](../../../InvoiceImport/tests/test_corrections.py) |
| `ksef_delta.unique` · 159 | P4 | план · `test_corrections_ksef_delta_unique` |
| `ksef_delta.date` · 164 | P4 | план · `test_corrections_ksef_delta_date` |
| `ksef_record` · 224 | P4 | план · `test_corrections_ksef_record` |

## correction_amounts

[correction_amounts](../../../InvoiceImport/correction_amounts.py) · [test_multi_corrections](../../../InvoiceImport/tests/test_multi_corrections.py) · Відкласти арифметику корект. Зміна ставки звіряє обидва стани

Імпорти — .domain, collections, decimal, re

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `money` · 13 | V1.1 | план · `test_correction_amounts_money` |
| `values` · 17 | V1.1 | план · `test_correction_amounts_values` |
| `tax` · 26 | V1.1 | план · `test_correction_amounts_tax` |
| `check` · 32 | V1.1 | план · `test_correction_amounts_check` |
| `_check` · 41 | V1.1 | план · `test_correction_amounts__check` |

## archive_sale

[archive_sale](../../../InvoiceImport/archive_sale.py) · [test_archive_sale](../../../InvoiceImport/tests/test_archive_sale.py) · Залишити як приклад одного макета. Неоднозначну адресу не вгадувати

Імпорти — .domain, .fk_reference, .legacy_ids, .validate, collections, datetime, decimal, re, unicodedata

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `canon` · 12 | F2 | план · `test_archive_sale_canon` |
| `amount` · 17 | F2 | план · `test_archive_sale_amount` |
| `date` · 22 | F2 | план · `test_archive_sale_date` |
| `address` · 27 | F2 | план · `test_archive_sale_address` |
| `header` · 41 | F2 | план · `test_archive_sale_header` |
| `header.single` · 42 | F2 | план · `test_archive_sale_header_single` |
| `header.following` · 47 | F2 | план · `test_archive_sale_header_following` |
| `parse` · 82 | F2 | [test_archive_sale.test_address](../../../InvoiceImport/tests/test_archive_sale.py) |
| `parse.single` · 87 | F2 | план · `test_archive_sale_parse_single` |
| `compare` · 121 | F2 | план · `test_archive_sale_compare` |

## read_xml

[read_xml](../../../InvoiceImport/read_xml.py) · [test_readers](../../../InvoiceImport/tests/test_readers.py) · Відкласти XML і KSeF. XML не отримує автоматичного допуску

Імпорти — .extract, .validate, lxml, pathlib

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `Offline.resolve` · 15 | F2 | план · `test_read_xml_Offline_resolve` |
| `proof` · 19 | F2 | план · `test_read_xml_proof` |
| `copy_fields` · 23 | F2 | план · `test_read_xml_copy_fields` |
| `fakturownia` · 32 | F2 | план · `test_read_xml_fakturownia` |
| `ksef` · 79 | F2 | план · `test_read_xml_ksef` |
| `read` · 113 | F2 | [test_readers.test_versions](../../../InvoiceImport/tests/test_readers.py) |

## intake_zip

[intake_zip](../../../InvoiceImport/intake_zip.py) · [test_readers](../../../InvoiceImport/tests/test_readers.py) · Відкласти ZIP. Архів у папці позначено без розпакування

Імпорти — .archive_sale, .correction_amounts, .corrections, .domain, .extract, .read_pdf, .storage, .validate, collections, datetime, decimal, hashlib, io, json, pathlib, pymupdf, re, zipfile

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `members` · 19 | F2 | план · `test_intake_zip_members` |
| `summary` · 41 | F2 | план · `test_intake_zip_summary` |
| `enrich` · 80 | F2 | план · `test_intake_zip_enrich` |
| `pdf_records` · 134 | F2 | план · `test_intake_zip_pdf_records` |
| `decide` · 218 | F2 | план · `test_intake_zip_decide` |
| `inspect` · 287 | F2 | план · `test_intake_zip_inspect` |
| `open_batch` · 303 | F2 | план · `test_intake_zip_open_batch` |

## fk_contract

[fk_contract](../../../InvoiceImport/fk_contract.py) · [test_fk](../../../InvoiceImport/tests/test_fk.py) · Перенести умови блокування. Застарілий план скасовує допуск

Імпорти — .amounts, .chart, .domain, .postings, .rules, .validate, datetime, re

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `test_format` · 50 | P7 | план · `test_fk_contract_test_format` |
| `test_contract` · 60 | P7 | [test_f25a.test_mixed_and_tamper](../../../InvoiceImport/tests/test_f25a.py) |
| `validate_profile` · 71 | P7 | план · `test_fk_contract_validate_profile` |
| `text` · 99 | P7 | план · `test_fk_contract_text` |
| `check_party` · 108 | P7 | план · `test_fk_contract_check_party` |
| `check_columns` · 139 | P7 | план · `test_fk_contract_check_columns` |
| `check` · 175 | P7 | [test_acceptance.test_person_reference](../../../InvoiceImport/tests/test_acceptance.py) |
| `require_export` · 238 | P7 | [test_fk.test_both_directions](../../../InvoiceImport/tests/test_fk.py) |

## fk_reference

[fk_reference](../../../InvoiceImport/fk_reference.py) · [test_fk](../../../InvoiceImport/tests/test_fk.py) · Використати як довідку структури. Відсутня секція зупиняє видачу

Імпорти — .domain, collections, decimal, re

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `sections` · 11 | P7 | план · `test_fk_reference_sections` |
| `values` · 15 | P7 | план · `test_fk_reference_values` |
| `one` · 19 | P7 | план · `test_fk_reference_one` |
| `audit` · 25 | P7 | [test_fk.test_archive_shapes](../../../InvoiceImport/tests/test_fk.py) |

## export_fk

[export_fk](../../../InvoiceImport/export_fk.py) · [test_batches](../../../InvoiceImport/tests/test_batches.py) · Залишити еталон TEST-1. Його TXT не можна видати як V1

Імпорти — .amounts, .domain, .fk_contract, .postings

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `render` · 9 | F2 | [test_batches.test_reader_rejects_mutations](../../../InvoiceImport/tests/test_batches.py) |
| `render.start` · 14 | F2 | план · `test_export_fk_render_start` |
| `render.end` · 21 | F2 | план · `test_export_fk_render_end` |
| `render.block` · 24 | F2 | план · `test_export_fk_render_block` |
| `render.money` · 28 | F2 | план · `test_export_fk_render_money` |

## verify_fk

[verify_fk](../../../InvoiceImport/verify_fk.py) · [test_batches](../../../InvoiceImport/tests/test_batches.py) · Виділити незалежний розбір. Підміна одного ID у байтах зупиняє видачу

Імпорти — .amounts, .domain, collections, decimal, re

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `parse` · 10 | P7 | план · `test_verify_fk_parse` |
| `amount` · 41 | P7 | план · `test_verify_fk_amount` |
| `_txt_fields` · 46 | P7 | план · `test_verify_fk__txt_fields` |
| `verify` · 50 | P7 | [test_batches.test_reader_rejects_mutations](../../../InvoiceImport/tests/test_batches.py) |
| `verify.take` · 92 | P7 | план · `test_verify_fk_verify_take` |

## saldeo_test

[saldeo_test](../../../InvoiceImport/saldeo_test.py) · [test_scan_folder](../../../InvoiceImport/tests/test_scan_folder.py) · Перепроєктувати за AMS. Історичний продаж виключено з нової партії

Імпорти — .annual_fk, .domain, .fk_directory, .fk_reference, .legacy_ids, .storage, .validate, .verify_fk, calendar, collections, decimal, json, pathlib, re, uuid

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `settlement` · 20 | P7 | план · `test_saldeo_test_settlement` |
| `cost` · 27 | P7 | план · `test_saldeo_test_cost` |
| `prepare` · 44 | P7 | [test_scan_folder.test_purchase_sale](../../../InvoiceImport/tests/test_scan_folder.py) |
| `render` · 87 | P7 | [test_annual.test_fk_fields](../../../InvoiceImport/tests/test_annual.py) |
| `render.start` · 89 | P7 | план · `test_saldeo_test_render_start` |
| `render.end` · 95 | P7 | план · `test_saldeo_test_render_end` |
| `render.block` · 97 | P7 | план · `test_saldeo_test_render_block` |
| `verify` · 136 | P7 | [test_annual.test_fk_fields](../../../InvoiceImport/tests/test_annual.py) |
| `build` · 216 | P7 | [test_annual.test_purchase_then_sale_same_saved_id](../../../InvoiceImport/tests/test_annual.py) |
| `commit_ids` · 264 | P3 · замінити | [test_annual.test_reservation_and_stale_preview](../../../InvoiceImport/tests/test_annual.py) |
| `save` · 287 | P7 | [test_annual.test_purchase_then_sale_same_saved_id](../../../InvoiceImport/tests/test_annual.py) |

## batches

[batches](../../../InvoiceImport/batches.py) · [test_batches](../../../InvoiceImport/tests/test_batches.py) · Замінити журнал станами імпорту. Повтор після збою не дублює прийняте

Імпорти — .chart, .domain, .export_fk, .fk_contract, .ids, .postings, .profiles, .rules, .sorter, .storage, .verify_fk, collections, hashlib, json, pathlib, re, tempfile

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `sha` · 16 | P7 | [test_batches.test_changed_during_write](../../../InvoiceImport/tests/test_batches.py) |
| `source_stamp` · 20 | P7 | план · `test_batches_source_stamp` |
| `prepare` · 31 | P7 | [test_batches.test_reader_rejects_mutations](../../../InvoiceImport/tests/test_batches.py) |
| `save_record` · 74 | P7 | план · `test_batches_save_record` |
| `history` · 78 | P7 | план · `test_batches_history` |
| `build` · 101 | P7 | [test_acceptance.test_person_reference](../../../InvoiceImport/tests/test_acceptance.py) |
| `reconcile` · 161 | P7 | [test_batches.test_partial](../../../InvoiceImport/tests/test_batches.py) |

## buffer_check

[buffer_check](../../../InvoiceImport/buffer_check.py) · [test_buffer](../../../InvoiceImport/tests/test_buffer.py) · Зберегти сценарій розбіжності. Імітація не підтверджує імпорт

Імпорти — .domain, .verify_fk, decimal

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `read_files` · 8 | P7 | [test_buffer.test_buffer_drift](../../../InvoiceImport/tests/test_buffer.py) |
| `reconcile` · 43 | P7 | [test_buffer.test_buffer_drift](../../../InvoiceImport/tests/test_buffer.py) |
| `rehearse` · 86 | P7 | план · `test_buffer_check_rehearse` |

## acceptance

[acceptance](../../../InvoiceImport/acceptance.py) · [test_acceptance](../../../InvoiceImport/tests/test_acceptance.py) · Перенести лише сценарії. Зміна даних скасовує погодження

Імпорти — .batches, .buffer_check, .chart, .domain, .fk_contract, .ids, .postings, .profiles, .review, .rules, .storage, .tests, .tests.test_readers, .tests.test_sorter, collections, uuid

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `samples` · 17 | F2 | план · `test_acceptance_samples` |
| `samples.pdf` · 22 | F2 | план · `test_acceptance_samples_pdf` |
| `Demo.__init__` · 43 | F2 | план · `test_acceptance_Demo___init__` |
| `Demo.scan` · 72 | F2 | план · `test_acceptance_Demo_scan` |
| `Demo.correct` · 76 | F2 | план · `test_acceptance_Demo_correct` |
| `Demo.refresh` · 83 | F2 | план · `test_acceptance_Demo_refresh` |
| `Demo.draft` · 126 | F2 | план · `test_acceptance_Demo_draft` |
| `Demo.source` · 155 | F2 | план · `test_acceptance_Demo_source` |
| `Demo.preview` · 160 | F2 | план · `test_acceptance_Demo_preview` |
| `Demo.confirm` · 173 | F2 | план · `test_acceptance_Demo_confirm` |

## cli

[cli](../../../InvoiceImport/cli.py) · [test_sorter](../../../InvoiceImport/tests/test_sorter.py) · Відкласти CLI. Перевірити відсутність запису при попередньому перегляді

Імпорти — .batches, .chart, .domain, .fk_contract, .ids, .postings, .profiles, .rules, .sorter, .storage, argparse, json

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `main` · 13 | F2 | [test_batches.test_cli](../../../InvoiceImport/tests/test_batches.py) |
| `main.run` · 81 | F2 | план · `test_cli_main_run` |

## window

[window](../../../InvoiceImport/window.py) · [test_acceptance](../../../InvoiceImport/tests/test_acceptance.py) · Замінити Tkinter. Перемикання фірми очищає попередній огляд

Імпорти — .acceptance, .annual_fk, .domain, .extract, .intake_zip, .review, .saldeo_test, .scan_window, .storage, collections, lxml, pathlib, pymupdf, sys, tempfile, tkinter

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `control` · 18 | P6 | план · `test_window_control` |
| `render` · 34 | P6 | [test_acceptance.test_mixed_pages](../../../InvoiceImport/tests/test_acceptance.py) |
| `Window.__init__` · 45 | P6 | план · `test_window_Window___init__` |
| `Window.error` · 99 | P6 | план · `test_window_Window_error` |
| `Window.clear` · 102 | P6 | план · `test_window_Window_clear` |
| `Window.select` · 113 | P6 | план · `test_window_Window_select` |
| `Window.scan_folder` · 126 | P6 | план · `test_window_Window_scan_folder` |
| `Window.archive` · 130 | P6 | план · `test_window_Window_archive` |
| `Window.archive.test_files` · 147 | P6 | план · `test_window_Window_archive_test_files` |
| `Window.add` · 191 | P6 | план · `test_window_Window_add` |
| `Window.scan` · 211 | P6 | план · `test_window_Window_scan` |
| `Window.refresh` · 222 | P6 | план · `test_window_Window_refresh` |
| `Window.selected` · 240 | P6 | план · `test_window_Window_selected` |
| `Window.choose` · 244 | P6 | план · `test_window_Window_choose` |
| `Window.show` · 264 | P6 | план · `test_window_Window_show` |
| `Window.page` · 287 | P6 | план · `test_window_Window_page` |
| `Window.page.draw` · 306 | P6 | план · `test_window_Window_page_draw` |
| `Window.correct` · 318 | P6 | план · `test_window_Window_correct` |
| `Window.defer` · 324 | P6 | план · `test_window_Window_defer` |
| `Window.approve` · 329 | P6 | план · `test_window_Window_approve` |
| `main` · 344 | P6 | план · `test_window_main` |

## scan_window

[scan_window](../../../InvoiceImport/scan_window.py) · [test_scan_folder](../../../InvoiceImport/tests/test_scan_folder.py) · Переписати огляд. Після правки видно джерело та новий результат

Імпорти — .annual_fk, .domain, .fk_directory, .saldeo_test, .scan_batch, .scan_ocr, .storage, PIL, collections, pathlib, queue, tempfile, threading, tkinter

| Функція · рядок | Етап | Виклик у F2 або план |
|---|---|---|
| `choose` · 17 | P6 | план · `test_scan_window_choose` |
| `choose.start` · 38 | P6 | план · `test_scan_window_choose_start` |
| `Review.__init__` · 49 | P6 | план · `test_scan_window_Review___init__` |
| `Review.__init__.work` · 151 | P6 | план · `test_scan_window_Review___init___work` |
| `Review.__init__.work.notify` · 152 | P6 | план · `test_scan_window_Review___init___work_notify` |
| `Review.destroyed` · 167 | P6 | план · `test_scan_window_Review_destroyed` |
| `Review.close` · 174 | P6 | план · `test_scan_window_Review_close` |
| `Review.poll` · 180 | P6 | план · `test_scan_window_Review_poll` |
| `Review.order` · 209 | P6 | план · `test_scan_window_Review_order` |
| `Review.refresh` · 214 | P6 | план · `test_scan_window_Review_refresh` |
| `Review.select` · 246 | P6 | план · `test_scan_window_Review_select` |
| `Review.load` · 258 | P6 | план · `test_scan_window_Review_load` |
| `Review.mark` · 266 | P6 | план · `test_scan_window_Review_mark` |
| `Review.edit` · 279 | P6 | план · `test_scan_window_Review_edit` |
| `Review.take` · 289 | P6 | план · `test_scan_window_Review_take` |
| `Review.show` · 295 | P6 | план · `test_scan_window_Review_show` |
| `Review.flip` · 308 | P6 | план · `test_scan_window_Review_flip` |
| `Review.scale` · 313 | P6 | план · `test_scan_window_Review_scale` |
| `Review.change` · 317 | P6 | план · `test_scan_window_Review_change` |
| `Review.join` · 326 | P6 | план · `test_scan_window_Review_join` |
| `Review.split` · 343 | P6 | план · `test_scan_window_Review_split` |
| `Review.lookup` · 348 | P6 | план · `test_scan_window_Review_lookup` |
| `Review.uncheck` · 375 | P6 | план · `test_scan_window_Review_uncheck` |
| `Review.approve` · 380 | P6 | план · `test_scan_window_Review_approve` |
| `Review.save` · 408 | P6 | план · `test_scan_window_Review_save` |
