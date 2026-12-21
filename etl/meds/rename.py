"""Catálogo semente curado RENAME 2024 + suporte a override CSV/JSON externo."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path

from etl.common import normalize_text


@dataclass(frozen=True, slots=True)
class RenameItem:
    dcb: str
    dcb_norm: str
    apresentacao: str
    componente: str  # CBAF | CESAF | CEAF_1A | CEAF_1B | CEAF_2 | CEAF_3 | ANEXO
    anexo: str


def _seed(dcb: str, apresentacao: str, componente: str, anexo: str) -> RenameItem:
    return RenameItem(
        dcb=dcb,
        dcb_norm=normalize_text(dcb),
        apresentacao=apresentacao,
        componente=componente,
        anexo=anexo,
    )


# Núcleo de alta frequência da RENAME 2024 (Portaria GM/MS nº 6.212/2024).
# Pode ser substituído integralmente via `--rename-file` (CSV ou JSON) no ETL.
CORE_RENAME_2024: tuple[RenameItem, ...] = (
    # CBAF — Componente Básico (Atenção Primária / UBS)
    _seed("Acetato de medroxiprogesterona", "150 mg/mL suspensão injetável", "CBAF", "Anexo I"),
    _seed("Ácido acetilsalicílico", "100 mg comprimido", "CBAF", "Anexo I"),
    _seed("Ácido fólico", "5 mg comprimido", "CBAF", "Anexo I"),
    _seed("Albendazol", "400 mg comprimido mastigável", "CBAF", "Anexo I"),
    _seed("Alendronato de sódio", "70 mg comprimido", "CBAF", "Anexo I"),
    _seed("Amoxicilina", "500 mg cápsula", "CBAF", "Anexo I"),
    _seed("Amoxicilina + clavulanato de potássio", "500 mg + 125 mg", "CBAF", "Anexo I"),
    _seed("Atenolol", "25 mg comprimido", "CBAF", "Anexo I"),
    _seed("Azitromicina", "500 mg comprimido", "CBAF", "Anexo I"),
    _seed("Besilato de anlodipino", "5 mg comprimido", "CBAF", "Anexo I"),
    _seed("Brometo de ipratrópio", "0,02 mg / 0,25 mg/mL", "CBAF", "Anexo I"),
    _seed("Budesonida", "32 mcg / 50 mcg spray nasal", "CBAF", "Anexo I"),
    _seed("Captopril", "25 mg comprimido", "CBAF", "Anexo I"),
    _seed("Carbidopa + levodopa", "25 mg + 250 mg comprimido", "CBAF", "Anexo I"),
    _seed("Cefalexina", "500 mg cápsula", "CBAF", "Anexo I"),
    _seed("Cloridrato de amitriptilina", "25 mg comprimido", "CBAF", "Anexo I"),
    _seed("Cloridrato de benserazida + levodopa", "25 mg + 100 mg", "CBAF", "Anexo I"),
    _seed("Cloridrato de fluoxetina", "20 mg cápsula", "CBAF", "Anexo I"),
    _seed("Cloridrato de metformina", "500 mg / 850 mg", "CBAF", "Anexo I"),
    _seed("Cloridrato de propranolol", "40 mg comprimido", "CBAF", "Anexo I"),
    _seed("Dipirona sódica", "500 mg comprimido", "CBAF", "Anexo I"),
    _seed("Dipropionato de beclometasona", "50 mcg / 200 mcg / 250 mcg", "CBAF", "Anexo I"),
    _seed("Espironolactona", "25 mg comprimido", "CBAF", "Anexo I"),
    _seed("Etinilestradiol + levonorgestrel", "0,03 mg + 0,15 mg", "CBAF", "Anexo I"),
    _seed("Furosemida", "40 mg comprimido", "CBAF", "Anexo I"),
    _seed("Glibenclamida", "5 mg comprimido", "CBAF", "Anexo I"),
    _seed("Hidroclorotiazida", "25 mg comprimido", "CBAF", "Anexo I"),
    _seed("Ibuprofeno", "600 mg comprimido", "CBAF", "Anexo I"),
    _seed("Insulina humana NPH", "100 UI/mL suspensão injetável", "CBAF", "Anexo I"),
    _seed("Insulina humana regular", "100 UI/mL solução injetável", "CBAF", "Anexo I"),
    _seed("Levotiroxina sódica", "50 mcg / 100 mcg comprimido", "CBAF", "Anexo I"),
    _seed("Loratadina", "10 mg comprimido", "CBAF", "Anexo I"),
    _seed("Losartana potássica", "50 mg comprimido", "CBAF", "Anexo I"),
    _seed("Maleato de enalapril", "10 mg comprimido", "CBAF", "Anexo I"),
    _seed("Maleato de timolol", "2,5 mg/mL / 5 mg/mL colírio", "CBAF", "Anexo I"),
    _seed("Noretisterona", "0,35 mg comprimido", "CBAF", "Anexo I"),
    _seed("Omeprazol", "20 mg cápsula", "CBAF", "Anexo I"),
    _seed("Paracetamol", "500 mg comprimido", "CBAF", "Anexo I"),
    _seed("Sinvastatina", "10 mg / 20 mg / 40 mg comprimido", "CBAF", "Anexo I"),
    _seed("Succinato de metoprolol", "25 mg comprimido", "CBAF", "Anexo I"),
    _seed("Sulfato de salbutamol", "100 mcg / 5 mg/mL", "CBAF", "Anexo I"),
    _seed("Sulfato ferroso", "40 mg Fe comprimido", "CBAF", "Anexo I"),
    _seed("Valerato de estradiol + enantato de noretisterona", "5 mg + 50 mg", "CBAF", "Anexo I"),
    # CESAF — Componente Estratégico
    _seed("Dolutegravir sódico", "50 mg comprimido", "CESAF", "Anexo II"),
    _seed("Entecavir", "0,5 mg comprimido", "CESAF", "Anexo II"),
    _seed("Isoniazida", "100 mg / 300 mg comprimido", "CESAF", "Anexo II"),
    _seed("Oseltamivir", "75 mg cápsula", "CESAF", "Anexo II"),
    _seed("Rifampicina", "300 mg cápsula", "CESAF", "Anexo II"),
    _seed("Sofosbuvir", "400 mg comprimido", "CESAF", "Anexo II"),
    _seed("Tenofovir + lamivudina + dolutegravir", "300 mg + 300 mg + 50 mg", "CESAF", "Anexo II"),
    # CEAF — Componente Especializado (Alto Custo)
    _seed("Adalimumabe", "40 mg solução injetável", "CEAF_1A", "Anexo III"),
    _seed("Atorvastatina cálcica", "10 mg / 20 mg / 40 mg", "CEAF_2", "Anexo III"),
    _seed("Azatioprina", "50 mg comprimido", "CEAF_1B", "Anexo III"),
    _seed("Ciprofibrato", "100 mg comprimido", "CEAF_2", "Anexo III"),
    _seed("Dapagliflozina", "10 mg comprimido", "CEAF_1B", "Anexo III"),
    _seed("Enoxaparina sódica", "40 mg / 60 mg seringa preenchida", "CEAF_1B", "Anexo III"),
    _seed("Etanercepte", "50 mg solução injetável", "CEAF_1A", "Anexo III"),
    _seed("Fingolimode", "0,5 mg cápsula", "CEAF_1A", "Anexo III"),
    _seed("Infliximabe", "100 mg pó liofilizado", "CEAF_1A", "Anexo III"),
    _seed("Metotrexato", "2,5 mg comprimido / injetável", "CEAF_2", "Anexo III"),
    _seed("Quetiapina", "25 mg / 100 mg / 200 mg", "CEAF_1B", "Anexo III"),
    _seed("Risperidona", "1 mg / 2 mg / 3 mg comprimido", "CEAF_3", "Anexo III"),
    _seed("Sacubitril + valsartana", "49 mg + 51 mg comprimido", "CEAF_1B", "Anexo III"),
    _seed("Tacrolimo", "1 mg / 5 mg cápsula", "CEAF_1A", "Anexo III"),
    _seed("Tiotrópio", "2,5 mcg solução para inalação", "CEAF_2", "Anexo III"),
    _seed("Ustequinumabe", "45 mg / 90 mg solução injetável", "CEAF_1A", "Anexo III"),
)


def load_rename_items(path: Path | None = None) -> list[RenameItem]:
    """Retorna itens da RENAME 2024 a partir de arquivo externo (JSON/CSV) ou núcleo embutido."""
    if path is None:
        return list(CORE_RENAME_2024)

    suffix = path.suffix.lower()
    items: list[RenameItem] = []
    if suffix == ".json":
        raw = json.loads(path.read_text(encoding="utf-8"))
        entries = raw if isinstance(raw, list) else raw.get("itens", [])
        for entry in entries:
            dcb = str(entry.get("dcb", "")).strip()
            if not dcb:
                continue
            items.append(
                RenameItem(
                    dcb=dcb,
                    dcb_norm=normalize_text(str(entry.get("dcb_norm") or dcb)),
                    apresentacao=str(entry.get("apresentacao", "")).strip(),
                    componente=str(entry.get("componente", "CBAF")).strip().upper(),
                    anexo=str(entry.get("anexo", "")).strip(),
                )
            )
    else:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=";")
            for row in reader:
                dcb = str(row.get("dcb") or row.get("DCB") or "").strip()
                if not dcb:
                    continue
                items.append(
                    RenameItem(
                        dcb=dcb,
                        dcb_norm=normalize_text(dcb),
                        apresentacao=str(
                            row.get("apresentacao") or row.get("APRESENTACAO") or ""
                        ).strip(),
                        componente=str(row.get("componente") or row.get("COMPONENTE") or "CBAF")
                        .strip()
                        .upper(),
                        anexo=str(row.get("anexo") or row.get("ANEXO") or "").strip(),
                    )
                )
    return items


__all__ = ["CORE_RENAME_2024", "RenameItem", "load_rename_items"]
