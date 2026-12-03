# HRPM 数据结构（仅字段说明，不含任何真实数据）

顶层类型: `dict`

## 顶层字段

- `version`: str
- `source_file`: str
- `imported_at`: str
- `months`: dict，键 `2026-04, 2026-05, 2026-06, 2026-07, 2026-08, 2026-09, 2026-10, 2026-11, 2026-12, 2027-09`
- `summary`: dict，键 `month_count, project_count, staff_count, by_stage, by_type, by_owner, staff_totals`
- `staff_profiles`: dict，键 `员工16, 员工36, 员工26, 员工38, 员工37, 员工10, 员工17, 员工29, 员工01, 员工35`
- `updated_at`: str