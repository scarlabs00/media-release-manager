"""Bencode (codificação de torrents) em Python puro — sem dependências."""
from __future__ import annotations

from typing import Any


def encode(value: Any) -> bytes:
    """Codifica int, bytes/str, list/tuple e dict (chaves ordenadas por bytes)."""
    if isinstance(value, bool):
        value = int(value)
    if isinstance(value, int):
        return b"i%de" % value
    if isinstance(value, bytes):
        return b"%d:%s" % (len(value), value)
    if isinstance(value, str):
        return encode(value.encode("utf-8"))
    if isinstance(value, (list, tuple)):
        return b"l" + b"".join(encode(v) for v in value) + b"e"
    if isinstance(value, dict):
        items = []
        for key, val in value.items():
            key_bytes = key.encode("utf-8") if isinstance(key, str) else bytes(key)
            items.append((key_bytes, encode(val)))
        items.sort(key=lambda kv: kv[0])
        return b"d" + b"".join(encode(k) + v for k, v in items) + b"e"
    raise TypeError(f"Tipo não suportado em bencode: {type(value)!r}")


def decode(data: bytes | str) -> Any:
    """Decodifica bencode; retorna bytes para strings (não tenta adivinhar encoding)."""
    if isinstance(data, str):
        data = data.encode("latin-1")
    value, index = _decode_at(data, 0)
    if index != len(data):
        raise ValueError(f"Dados extras após o fim do bencode (posição {index}).")
    return value


def _decode_at(data: bytes, index: int) -> tuple[Any, int]:
    if index >= len(data):
        raise ValueError("Fim inesperado dos dados.")
    char = data[index:index + 1]
    if char == b"i":
        end = data.index(b"e", index)
        return int(data[index + 1:end]), end + 1
    if char == b"l":
        index += 1
        out = []
        while data[index:index + 1] != b"e":
            item, index = _decode_at(data, index)
            out.append(item)
        return out, index + 1
    if char == b"d":
        index += 1
        out: dict[bytes, Any] = {}
        while data[index:index + 1] != b"e":
            key, index = _decode_at(data, index)
            if not isinstance(key, bytes):
                raise ValueError("Chave de dicionário precisa ser string.")
            val, index = _decode_at(data, index)
            out[key] = val
        return out, index + 1
    if char.isdigit():
        colon = data.index(b":", index)
        length = int(data[index:colon])
        start = colon + 1
        end = start + length
        if end > len(data):
            raise ValueError("String truncada.")
        return data[start:end], end
    raise ValueError(f"Token inválido na posição {index}: {char!r}")


def decode_str_keys(value: Any) -> Any:
    """Converte chaves/valores bytes em str (útil para exibir metadados)."""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, dict):
        return {decode_str_keys(k): decode_str_keys(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decode_str_keys(v) for v in value]
    return value
