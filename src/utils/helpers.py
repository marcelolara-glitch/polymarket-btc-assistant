"""
Utilitários gerais: formatação, temporização e logging.
Portado do original JavaScript para Python.
"""

import csv
import os
import time
from datetime import datetime, timezone
from typing import Optional


def clamp(value: float, min_val: float, max_val: float) -> float:
    """Limita um valor entre min_val e max_val."""
    return max(min_val, min(max_val, value))


def format_number(value: Optional[float], decimals: int = 0) -> str:
    """
    Formata um número com o número especificado de casas decimais.

    Args:
        value: Valor numérico a formatar.
        decimals: Número de casas decimais.

    Returns:
        String formatada, ou '-' se o valor for None.
    """
    if value is None:
        return "-"
    return f"{value:,.{decimals}f}"


def format_pct(value: Optional[float], decimals: int = 2) -> str:
    """
    Formata um valor como porcentagem.

    Args:
        value: Valor entre -1 e 1 (ex: 0.05 = 5%).
        decimals: Número de casas decimais.

    Returns:
        String formatada como porcentagem, ou '-' se o valor for None.
    """
    if value is None:
        return "-"
    return f"{value * 100:+.{decimals}f}%"


def format_prob_pct(value: Optional[float], digits: int = 0) -> str:
    """
    Formata uma probabilidade (0 a 1) como porcentagem.

    Args:
        value: Probabilidade entre 0 e 1.
        digits: Número de casas decimais.

    Returns:
        String formatada, ou '-' se o valor for None.
    """
    if value is None:
        return "-"
    return f"{value * 100:.{digits}f}%"


def get_candle_window_timing(window_minutes: int = 15) -> dict:
    """
    Calcula o tempo restante até o próximo fechamento de janela de candle.

    Args:
        window_minutes: Duração da janela em minutos (padrão: 15).

    Returns:
        Dicionário com 'elapsed_minutes' e 'remaining_minutes'.
    """
    now = datetime.now(timezone.utc)
    minutes_since_midnight = now.hour * 60 + now.minute + now.second / 60
    elapsed = minutes_since_midnight % window_minutes
    remaining = window_minutes - elapsed
    return {
        "elapsed_minutes": elapsed,
        "remaining_minutes": remaining,
    }


def sleep(seconds: float):
    """Pausa a execução pelo número de segundos especificado."""
    time.sleep(seconds)


def ensure_dir(path: str):
    """Cria o diretório especificado se ele não existir."""
    os.makedirs(path, exist_ok=True)


def append_csv_row(filepath: str, row: dict, headers: list[str]):
    """
    Adiciona uma linha ao arquivo CSV especificado.
    Cria o arquivo e escreve o cabeçalho se ele não existir.

    Args:
        filepath: Caminho completo do arquivo CSV.
        row: Dicionário com os dados da linha.
        headers: Lista de nomes das colunas.
    """
    file_exists = os.path.isfile(filepath)
    ensure_dir(os.path.dirname(filepath) or ".")

    with open(filepath, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        if not file_exists:
            writer.writeheader()
        writer.writerow({h: row.get(h, "") for h in headers})


def get_btc_session(now: Optional[datetime] = None) -> str:
    """
    Identifica a sessão de mercado atual com base no horário UTC.

    Returns:
        Nome da sessão: 'Asia', 'Europe', 'US', 'Europe/US overlap',
        'Asia/Europe overlap' ou 'Off-hours'.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    h = now.hour

    in_asia = 0 <= h < 8
    in_europe = 7 <= h < 16
    in_us = 13 <= h < 22

    if in_europe and in_us:
        return "Europe/US overlap"
    if in_asia and in_europe:
        return "Asia/Europe overlap"
    if in_asia:
        return "Asia"
    if in_europe:
        return "Europe"
    if in_us:
        return "US"
    return "Off-hours"
