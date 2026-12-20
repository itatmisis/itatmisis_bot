"""Render a sample order with fictional data, without a database or Telegram."""
from pathlib import Path
import argparse
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from academic_credit.exports import order_docx
from academic_credit.models import Campaign


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    config = Campaign(
        title="Тестовый семестр",
        starts_on="2026-09-01",
        ends_on="2027-01-31",
        rules="Тестовые правила для проверки документа.",
        order_date="20.12.2026",
        order_number="ПРИМЕР",
        signatory="Тестовый подписант",
        session_label="зимней промежуточной аттестации 2026/2027 учебного года",
    ).model_dump(mode="json")
    records = []
    for appendix in (1, 2, 3):
        for number in range(1, 4):
            records.append(
                {
                    "id": str(uuid4()),
                    "appendix": appendix,
                    "name": f"Тестовый Студент {number}",
                    "educational_group": "БИВТ-26-1",
                    "data": {
                        "course": {
                            "name": "Объектно-ориентированное программирование",
                            "teacher": "Примеров Пётр Петрович",
                            "restricted": appendix == 3,
                            "benefit": "Повышение оценки на 1 балл"
                            if appendix == 3
                            else "Отлично / зачтено",
                            "conditions": "Не менее 60 баллов БРС. Условие проверено членом комиссии."
                            if appendix == 3
                            else "",
                        }
                    },
                }
            )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(
        order_docx({"campaign": {"config": config}, "records": records})
    )
    print(args.output.resolve())


if __name__ == "__main__":
    main()
