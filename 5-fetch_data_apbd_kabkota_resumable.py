"""Fetch APBD kabupaten/kota data with a persistent, resumable target list.

Run from this directory. The target CSV is intentionally kept separate from
the legacy scraper and can be edited to add or change fetch targets.
"""

import os
import time
from pathlib import Path

import pandas as pd
import requests


BASE_DIR = Path(__file__).resolve().parent
TARGET_FILE = BASE_DIR / "daftar_target_fetch_apbd_kabkota.csv"
RETRY_DELAY_SECONDS = 60
REQUEST_TIMEOUT_SECONDS = 45
OUTPUT_COLUMNS = [
    "namapemda", "provinsi", "tahun", "level1coa90", "level2coa90",
    "level3coa90", "jenis", "nilai",
]
TARGET_COLUMNS = [
    "tahun", "kodewilayah", "kodesubwilayah", "kodepemda", "namapemda",
    "provinsi", "status_fetch",
]


def save_targets(targets):
    """Write status updates atomically so an interrupted write can be retried."""
    temp_file = TARGET_FILE.with_suffix(TARGET_FILE.suffix + ".tmp")
    targets.to_csv(temp_file, index=False)
    os.replace(temp_file, TARGET_FILE)


def response_to_rows(payload, target):
    rows = []
    for group in payload["data"].values():
        level2_groups = group["level2"]
        for subgroup in level2_groups.values() if isinstance(level2_groups, dict) else level2_groups:
            level3_items = subgroup["level3"]
            for item in level3_items.values() if isinstance(level3_items, dict) else level3_items:
                common = {
                    "namapemda": target["namapemda"],
                    "provinsi": target["provinsi"],
                    "tahun": target["tahun"],
                    "level1coa90": item["level1coa90"],
                    "level2coa90": item["level2coa90"],
                    "level3coa90": item["level3coa90"],
                }
                rows.append({**common, "jenis": "Anggaran", "nilai": item["nilaianggaran"]})
                rows.append({**common, "jenis": "Realisasi", "nilai": item["nilairealisasi"]})
    return rows


def append_rows(rows, year):
    output_file = BASE_DIR / f"data_apbd_kabkota_level3-{year}.csv"
    frame = pd.DataFrame(rows, columns=OUTPUT_COLUMNS)
    write_header = not output_file.exists() or output_file.stat().st_size == 0
    frame.to_csv(output_file, mode="a", header=write_header, index=False)
    return output_file


def main():
    if not TARGET_FILE.exists():
        raise FileNotFoundError(
            f"Daftar target tidak ditemukan: {TARGET_FILE}. "
            "Buat daftar_target_fetch_apbd_kabkota.csv terlebih dahulu."
        )

    targets = pd.read_csv(TARGET_FILE, dtype=str).fillna("")
    missing = [column for column in TARGET_COLUMNS if column not in targets.columns]
    if missing:
        raise ValueError(f"Kolom daftar target tidak lengkap: {', '.join(missing)}")

    session = requests.Session()
    total = len(targets)
    for index in targets.index:
        if targets.at[index, "status_fetch"].strip().lower() in {"sudah berhasil", "sudah"}:
            continue

        target = targets.loc[index].to_dict()
        year = target["tahun"].strip()
        url = "https://jaga.id/api/v5/kemenkeu-apbd/get-apbd"
        params = {
            "tipe": "apbd",
            "tahun": year,
            "kodewilayah": target["kodewilayah"],
            "kodesubwilayah": target["kodesubwilayah"],
        }
        while True:
            try:
                response = session.get(url, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
                response.raise_for_status()
                payload = response.json()
                api_data = payload.get("data")
                if api_data is None or api_data == []:
                    api_data = {}
                if not isinstance(api_data, dict):
                    raise ValueError("Respons API tidak berisi objek 'data' yang valid")
                payload["data"] = api_data

                rows = response_to_rows(payload, target)
                output_file = append_rows(rows, year)
                targets.at[index, "status_fetch"] = "sudah berhasil"
                save_targets(targets)
                print(
                    f"[{index + 1}/{total}] {target['namapemda']} ({year}): "
                    f"{len(rows)} baris ditambahkan ke {output_file.name}"
                )
                break
            except (requests.RequestException, ValueError, KeyError, TypeError) as error:
                print(
                    f"Fetch gagal untuk {target['namapemda']} ({year}): {error}. "
                    f"Coba lagi dalam {RETRY_DELAY_SECONDS} detik."
                )
                time.sleep(RETRY_DELAY_SECONDS)

    print("Semua target berstatus sudah berhasil.")


if __name__ == "__main__":
    main()
