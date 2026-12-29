import pytest
from fastapi.testclient import TestClient
from app import config as C,db as D
from app.main import app,rate
@pytest.fixture
def api(tmp_path,monkeypatch):
    monkeypatch.setattr(C,"DB",tmp_path/"test.sqlite3")
    files=tmp_path/"files";files.mkdir()
    monkeypatch.setattr(C,"FILES",files)
    monkeypatch.setattr(C,"TOKEN","test-token")
    monkeypatch.setattr(C,"LLM_URL","")
    monkeypatch.setattr(C,"EMBED_MODEL","")
    rate.clear()
    with TestClient(app,headers={"Authorization":"Bearer test-token"}) as client:
        yield client
