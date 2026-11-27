"""Testes da lógica de limite de downloads (sem rede)."""
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import database as db  # noqa: E402


class _Q:
    def __init__(self, store):
        self.store, self.filtros = store, {}

    def update(self, dados):
        self.dados = dados
        return self

    def eq(self, col, val):
        self.filtros[col] = val
        return self

    def execute(self):
        linha = self.store
        ok = all(linha.get(c) == v for c, v in self.filtros.items())
        if ok:
            linha.update(self.dados)
        return types.SimpleNamespace(data=[dict(linha)] if ok else [])


class _Client:
    def __init__(self, linha):
        self.linha = linha

    def table(self, _):
        return _Q(self.linha)


def test_limite_de_dois_downloads(monkeypatch):
    linha = {"id": 1, "downloads": 0}
    monkeypatch.setattr(db, "get_client", lambda: _Client(linha))
    doc = dict(linha)
    assert db.registrar_download(doc) is True
    assert db.registrar_download(doc) is True
    assert db.registrar_download(doc) is False  # terceiro bloqueado
    assert linha["downloads"] == 2


def test_corrida_nao_ultrapassa_limite(monkeypatch):
    linha = {"id": 1, "downloads": 1}
    monkeypatch.setattr(db, "get_client", lambda: _Client(linha))
    a, b = {"id": 1, "downloads": 1}, {"id": 1, "downloads": 1}  # duas abas com leitura velha
    assert db.registrar_download(a) is True
    assert db.registrar_download(b) is False
    assert linha["downloads"] == 2


def test_sem_coluna_gera_erro_claro():
    with pytest.raises(db.DatabaseError, match="migração"):
        db.registrar_download({"id": 1})
