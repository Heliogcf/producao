from __future__ import annotations
from datetime import date
from dateutil import parser
from flask import (
    Flask, render_template_string, request, redirect, url_for, flash
)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text
import csv, io

# ==========================
# Configuração básica
# ==========================
app = Flask(__name__)
app.config["SECRET_KEY"] = "troque-esta-chave"
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///gestor.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

# ==========================
# Status fixos (catálogo)
# ==========================

# Lista canônica (o que entra e é mostrado no sistema)
# Lista canônica
STATUS_OPCOES = [
    "Pendente",
    "Em Produção",
    "Aguardando Produção",
    "Aguardando Cliente",
    "Expedição",
    "Em análise",
    "Embalagem",
    "Cancelado",
]
STATUS_ALLOWED = set(STATUS_OPCOES)

# Badge/cores
STATUS_BADGE = {
    "Pendente": "danger",
    "Em Produção": "primary",
    "Aguardando Produção": "warning",
    "Aguardando Cliente": "secondary",
    "Expedição": "primary",
    "Em análise": "info",
    "Embalagem": "success",
    "Cancelado": "dark",
}

def badge_for(status: str) -> str:
    return STATUS_BADGE.get(status, "secondary")

def normalize_status(s: str | None) -> str:
    """
    Normaliza variações (caixa, acento, hífen/underscore, abreviações) para um dos STATUS_OPCOES.
    Se não reconhecido, volta 'Pendente'.
    """
    if not s:
        return "Pendente"

    s_norm = " ".join(
        str(s).strip().lower()
        .replace("_", " ")
        .replace("-", " ")
        .split()
    )

    aliases = {
        # Pendente
        "pendente": "Pendente",

        # Em Produção
        "em producao": "Em Produção",
        "em produção": "Em Produção",
        "producao": "Em Produção",

        # Aguardando Produção
        "aguardando producao": "Aguardando Produção",
        "aguardando produção": "Aguardando Produção",

        # Aguardando Cliente
        "aguardando cliente": "Aguardando Cliente",
        "aguardandocliente": "Aguardando Cliente",
        "aguardando": "Aguardando Cliente",

        # Expedição
        "expedicao": "Expedição",
        "expedição": "Expedição",

        
        # Em análise
        "em analise": "Em análise",
        "em análise": "Em análise",
        "analise": "Em análise",

    
        # Concluído
        "concluido": "Embalagem",
        "embalado": "Embalagem",
        "finalizado": "Embalagem",

        # Cancelado
        "cancelado": "Cancelado",
    }

    canon = aliases.get(s_norm, s.strip())
    return canon if canon in STATUS_ALLOWED else "Pendente"

# ==========================
# Modelo
# ==========================
class Operacao(db.Model):
    __tablename__ = "operacoes"
    id = db.Column(db.Integer, primary_key=True)

    cliente = db.Column(db.String(120), nullable=False)
    cod_produto = db.Column(db.String(60), nullable=False)
    recebimento = db.Column(db.Date, nullable=True)
    cp = db.Column(db.String(60), nullable=True)
    op = db.Column(db.String(60), nullable=True)
    codigo_interno = db.Column(db.String(60), nullable=True)
    descricao = db.Column(db.String(255), nullable=True)
    sequencia = db.Column(db.String(40), nullable=True)
    qtd_lote = db.Column(db.Integer, nullable=True)
    data_entrega = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(40), nullable=False, default="Pendente")
    historico = db.Column(db.Text, nullable=True)
    saldo_pedido = db.Column(db.Integer, nullable=True)

    def __repr__(self):
        return f"<Operacao {self.id} OP={self.op!r} Seq={self.sequencia!r} Prod={self.cod_produto!r}>"

with app.app_context():
    db.create_all()

    # Use a MESMA lista do catálogo para os gatilhos
    vals = "', '".join(STATUS_OPCOES)

    db.session.execute(text("DROP TRIGGER IF EXISTS trg_oper_status_check_ins"))
    db.session.execute(text("DROP TRIGGER IF EXISTS trg_oper_status_check_upd"))

    db.session.execute(text(f"""
        CREATE TRIGGER trg_oper_status_check_ins
        BEFORE INSERT ON operacoes
        WHEN NEW.status NOT IN ('{vals}')
        BEGIN
          SELECT RAISE(ABORT, 'Status inválido');
        END;
    """))

    db.session.execute(text(f"""
        CREATE TRIGGER trg_oper_status_check_upd
        BEFORE UPDATE OF status ON operacoes
        WHEN NEW.status NOT IN ('{vals}')
        BEGIN
          SELECT RAISE(ABORT, 'Status inválido');
        END;
    """))

    db.session.commit()

# ==========================
# Helpers
# ==========================
def to_int(val, default=0):
    try:
        if val is None or str(val).strip() == "":
            return default
        return int(str(val).strip().replace(".", "").replace(",", ""))
    except Exception:
        return default

def to_date(val):
    if not val:
        return None
    try:
        return parser.parse(str(val)).date()
    except Exception:
        return None

def parse_date_input(field_name: str):
    return to_date(request.form.get(field_name))

# ==========================
# Templates embutidos
# ==========================
BASE_HTML = """
<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>Gestor de Operações</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <style>
    body { background:#f6f7fb; }
    .badge { font-size:.8rem; }
    .card .display-6 { font-weight:700; }
  </style>
</head>
<body>
<nav class="navbar navbar-expand-lg navbar-dark bg-dark">
  <div class="container-fluid">
    <a class="navbar-brand" href="{{ url_for('home') }}">Gestor</a>
    <div class="navbar-nav">
      <a class="nav-link" href="{{ url_for('home') }}">Resumo</a>
      <a class="nav-link" href="{{ url_for('listar') }}">Pedidos</a>
      <a class="nav-link" href="{{ url_for('novo') }}">Novo</a>
      <a class="nav-link" href="{{ url_for('importar_csv') }}">Importar CSV</a>
    </div>
  </div>
</nav>
<div class="container py-4">
  {% with messages = get_flashed_messages(with_categories=true) %}
    {% if messages %}
      {% for category, message in messages %}
        <div class="alert alert-{{ 'warning' if category=='message' else category }} mb-3">{{ message }}</div>
      {% endfor %}
    {% endif %}
  {% endwith %}
  {% block content %}{% endblock %}
</div>
</body>
</html>
"""

RESUMO_HTML = """
{% extends 'base.html' %}
{% block content %}
<h3>Resumo</h3>

<div class="row g-3 mb-4">
  {% for status, total in resumo_status %}
  <div class="col-md-2">
    <div class="card text-center shadow-sm">
      <div class="card-body">
        <div class="fs-6 text-muted">{{ status }}</div>
        <div class="display-6">{{ total }}</div>
      </div>
    </div>
  </div>
  {% endfor %}
</div>

<h5>Próximas entregas</h5>
<table class="table table-sm">
  <thead>
    <tr><th>Data</th><th>Cliente</th><th>Produto</th><th>OP</th><th>Status</th></tr>
  </thead>
  <tbody>
    {% for r in proximos %}
    <tr>
      <td>{{ r.data_entrega }}</td>
      <td>{{ r.cliente }}</td>
      <td>{{ r.cod_produto }}</td>
      <td>{{ r.op or '-' }}</td>
      <td>{{ r.status }}</td>
    </tr>
    {% endfor %}
  </tbody>
</table>
{% endblock %}
"""


LISTAGEM_HTML = """
{% extends 'base.html' %}
{% block content %}
<div class="d-flex justify-content-between align-items-center">
  <h3>Pedidos</h3>
  <a class="btn btn-success" href="{{ url_for('novo') }}">Novo</a>
</div>
<form class="row g-2 align-items-end mb-3">
  <div class="col-md-4">
    <label class="form-label">Cliente</label>
    <input class="form-control" name="cliente" value="{{ request.args.get('cliente') or '' }}">
  </div>
  <div class="col-md-4">
    <label class="form-label">Status</label>
    <select class="form-select" name="status">
      <option value="">Todos</option>
      {% for s in status_opcoes %}
      <option value="{{s}}" {% if request.args.get('status')==s %}selected{% endif %}>{{s}}</option>
      {% endfor %}
    </select>
  </div>
  <div class="col-md-4">
    <button class="btn btn-outline-primary" type="submit">Filtrar</button>
  </div>
</form>

<table class="table table-sm table-striped align-middle">
  <thead>
    <tr>
      <th>#</th><th>Cliente</th><th>Cod_produto</th><th>OP</th>
      <th>Sequência</th><th>Qtd</th><th>Entrega</th><th>Status</th><th>Ações</th>
    </tr>
  </thead>
  <tbody>
  {% for r in dados %}
    <tr>
      <td>{{ r.id }}</td>
      <td>{{ r.cliente }}</td>
      <td>{{ r.cod_produto }}</td>
      <td>{{ r.op or '-' }}</td>
      <td>{{ r.sequencia or '-' }}</td>
      <td>{{ r.qtd_lote or 0 }}</td>
      <td>{{ r.data_entrega or '' }}</td>
      <td><span class="badge bg-{{ badge_for(r.status) }}">{{ r.status }}</span></td>
      <td class="d-flex gap-2">
        <a class="btn btn-sm btn-primary" href="{{ url_for('editar', operacao_id=r.id) }}">Editar</a>
        <form method="post" action="{{ url_for('excluir', operacao_id=r.id) }}" onsubmit="return confirm('Excluir registro #{{r.id}}?')">
          <button class="btn btn-sm btn-outline-danger">Excluir</button>
        </form>
      </td>
    </tr>
  {% endfor %}
  </tbody>
</table>
{% endblock %}
"""

FORM_HTML = """
{% extends 'base.html' %}
{% block content %}
<h3>{{ 'Editar' if dado else 'Novo' }} registro</h3>
<form method="post" class="row g-3">
  <div class="col-md-4">
    <label class="form-label">Cliente*</label>
    <input name="cliente" class="form-control" required value="{{ dado.cliente if dado else '' }}">
  </div>
  <div class="col-md-4">
    <label class="form-label">Cod_produto*</label>
    <input name="cod_produto" class="form-control" required value="{{ dado.cod_produto if dado else '' }}">
  </div>
  <div class="col-md-4">
    <label class="form-label">Recebimento</label>
    <input type="date" name="recebimento" class="form-control" value="{{ dado.recebimento if dado and dado.recebimento else '' }}">
  </div>

  <div class="col-md-3">
    <label class="form-label">CP</label>
    <input name="cp" class="form-control" value="{{ dado.cp if dado else '' }}">
  </div>
  <div class="col-md-3">
    <label class="form-label">OP</label>
    <input name="op" class="form-control" value="{{ dado.op if dado else '' }}">
  </div>
  <div class="col-md-3">
    <label class="form-label">Codigo interno</label>
    <input name="codigo_interno" class="form-control" value="{{ dado.codigo_interno if dado else '' }}">
  </div>
  <div class="col-md-3">
    <label class="form-label">Sequencia</label>
    <input name="sequencia" class="form-control" value="{{ dado.sequencia if dado else '' }}">
  </div>

  <div class="col-md-3">
    <label class="form-label">Qtd lote</label>
    <input type="number" name="qtd_lote" class="form-control" value="{{ dado.qtd_lote if dado else '' }}">
  </div>
  <div class="col-md-3">
    <label class="form-label">Data entrega</label>
    <input type="date" name="data_entrega" class="form-control" value="{{ dado.data_entrega if dado and dado.data_entrega else '' }}">
  </div>
  <div class="col-md-3">
    <label class="form-label">Status*</label>
    <select name="status" class="form-select" required>
      {% for s in status_opcoes %}
      <option value="{{s}}" {% if dado and dado.status==s %}selected{% endif %}>{{s}}</option>
      {% endfor %}
    </select>
  </div>
  <div class="col-md-3">
    <label class="form-label">Saldo do pedido</label>
    <input type="number" name="saldo_pedido" class="form-control" value="{{ dado.saldo_pedido if dado else '' }}">
  </div>

  <div class="col-12">
    <label class="form-label">Descrição</label>
    <input name="descricao" class="form-control" value="{{ dado.descricao if dado else '' }}">
  </div>
  <div class="col-12">
    <label class="form-label">Histórico / Observações</label>
    <textarea name="historico" class="form-control" rows="3">{{ dado.historico if dado else '' }}</textarea>
  </div>

  <div class="col-12 d-flex gap-2">
    <button class="btn btn-primary" type="submit">Salvar</button>
    <a class="btn btn-secondary" href="{{ url_for('listar') }}">Cancelar</a>
  </div>
</form>
{% endblock %}
"""

IMPORTAR_HTML = """
{% extends 'base.html' %}
{% block content %}
<h3>Importar CSV</h3>
<p class="text-muted">Upload de .csv com cabeçalhos equivalentes aos campos. Aceita vírgula ou ponto-e-vírgula, UTF-8/ISO-8859-1.</p>

<form method="post" enctype="multipart/form-data" class="d-flex gap-3 align-items-center mb-3">
  <input type="file" name="arquivo" accept=".csv" class="form-control" required>
  <button class="btn btn-primary" type="submit">Importar</button>
</form>

<div class="card">
  <div class="card-body">
    <strong>Cabeçalhos esperados (ou variações):</strong>
    <pre class="mb-0">Cliente;Cod_produto;Recebimento;CP;OP;Codigo_interno;Descricao;Sequencia;Qtd_lote;Data_entrega;Status;Historico;Saldo_pedido</pre>
    <small class="text-muted">Variações aceitas: "Sequência", "Squencia", "Codigo interno", "Saldo do pedido", etc.</small>
  </div>
</div>
{% endblock %}
"""

# Registrar o template base
app.jinja_loader.mapping = {"base.html": BASE_HTML}

# ==========================
# Rotas
# ==========================
@app.get("/")
def home():
    resumo_status = (
        db.session.query(Operacao.status, db.func.count(Operacao.id))
        .group_by(Operacao.status)
        .all()
    )
    proximos = (
        Operacao.query
        .filter(Operacao.data_entrega.isnot(None))
        .order_by(Operacao.data_entrega.asc())
        .limit(10)
        .all()
    )
    return render_template_string(
        RESUMO_HTML,
        resumo_status=resumo_status,
        proximos=proximos,
        badge_for=badge_for,
    )

@app.route("/novo", methods=["GET", "POST"])
def novo():
    if request.method == "POST":
        op = Operacao(
            cliente=request.form.get("cliente") or "",
            cod_produto=request.form.get("cod_produto") or "",
            recebimento=parse_date_input("recebimento"),
            cp=request.form.get("cp") or None,
            op=request.form.get("op") or None,
            codigo_interno=request.form.get("codigo_interno") or None,
            descricao=request.form.get("descricao") or None,
            sequencia=request.form.get("sequencia") or None,
            qtd_lote=to_int(request.form.get("qtd_lote")),
            data_entrega=parse_date_input("data_entrega"),
            status=normalize_status(request.form.get("status")),
            historico=request.form.get("historico") or None,
            saldo_pedido=to_int(request.form.get("saldo_pedido")),
        )
        db.session.add(op)
        db.session.commit()
        flash("Registro salvo com sucesso!", "success")
        return redirect(url_for("listar"))
    return render_template_string(FORM_HTML, dado=None, status_opcoes=STATUS_OPCOES, badge_for=badge_for)

@app.route("/editar/<int:operacao_id>", methods=["GET", "POST"])
def editar(operacao_id):
    op = Operacao.query.get_or_404(operacao_id)
    if request.method == "POST":
        op.cliente = request.form.get("cliente") or op.cliente
        op.cod_produto = request.form.get("cod_produto") or op.cod_produto
        op.recebimento = parse_date_input("recebimento")
        op.cp = request.form.get("cp") or None
        op.op = request.form.get("op") or None
        op.codigo_interno = request.form.get("codigo_interno") or None
        op.descricao = request.form.get("descricao") or None
        op.sequencia = request.form.get("sequencia") or None
        op.qtd_lote = to_int(request.form.get("qtd_lote"))
        op.data_entrega = parse_date_input("data_entrega")
        op.status = normalize_status(request.form.get("status")) or op.status
        op.historico = request.form.get("historico") or None
        op.saldo_pedido = to_int(request.form.get("saldo_pedido"))
        db.session.commit()
        flash("Registro atualizado!", "success")
        return redirect(url_for("listar"))
    return render_template_string(FORM_HTML, dado=op, status_opcoes=STATUS_OPCOES, badge_for=badge_for)

@app.post("/excluir/<int:operacao_id>")
def excluir(operacao_id):
    op = Operacao.query.get_or_404(operacao_id)
    db.session.delete(op)
    db.session.commit()
    flash("Registro excluído.", "info")
    return redirect(url_for("listar"))

@app.get("/pedidos")
def listar():
    status_filtro = request.args.get("status")
    cliente_filtro = request.args.get("cliente")
    q = Operacao.query
    if status_filtro:
        q = q.filter(Operacao.status == status_filtro)
    if cliente_filtro:
        q = q.filter(Operacao.cliente.ilike(f"%{cliente_filtro}%"))
    dados = q.order_by(Operacao.id.desc()).limit(500).all()
    return render_template_string(LISTAGEM_HTML, dados=dados, status_opcoes=STATUS_OPCOES, badge_for=badge_for)

@app.route("/importar", methods=["GET", "POST"])
def importar_csv():
    if request.method == "POST":
        file = request.files.get("arquivo")
        if not file or file.filename == "":
            flash("Selecione um arquivo CSV.", "warning")
            return redirect(url_for("importar_csv"))

        contents = file.read()
        decoded = None
        for enc in ("utf-8-sig", "utf-8", "iso-8859-1"):
            try:
                decoded = contents.decode(enc)
                break
            except Exception:
                continue
        if decoded is None:
            flash("Não foi possível decodificar o CSV (tente UTF-8).", "danger")
            return redirect(url_for("importar_csv"))

        # Detecta separador pelo cabeçalho
        first_line = decoded.splitlines()[0] if decoded.splitlines() else ""
        delimiter = ";" if ";" in first_line and "," not in first_line else ","
        reader = csv.DictReader(io.StringIO(decoded), delimiter=delimiter)

        MAP = {
            "cliente": "cliente",
            "cod_produto": "cod_produto", "cod_produto ": "cod_produto",
            "recebimento": "recebimento",
            "cp": "cp",
            "op": "op",
            "codigo_interno": "codigo_interno", "codigo interno": "codigo_interno",
            "descricao": "descricao",
            "sequencia": "sequencia", "sequência": "sequencia", "squencia": "sequencia",
            "qtd_lote": "qtd_lote", "qtd lote": "qtd_lote",
            "data_entrega": "data_entrega", "data de entrega": "data_entrega",
            "status": "status",
            "historico": "historico",
            "saldo_pedido": "saldo_pedido", "saldo do pedido": "saldo_pedido",
        }

        def find_existente(opv, seqv, codv):
            q = Operacao.query
            q = q.filter(Operacao.op == opv) if opv else q.filter(Operacao.op.is_(None))
            q = q.filter(Operacao.sequencia == seqv) if seqv else q.filter(Operacao.sequencia.is_(None))
            q = q.filter(Operacao.cod_produto == codv) if codv else q.filter(Operacao.cod_produto.is_(None))
            return q.first()

        inseridos = 0
        atualizados = 0
        erros = 0

        for row in reader:
            try:
                norm = { (k or "").strip().lower(): (v if v is not None else "") for k, v in row.items() }
                data = {}
                for k, v in norm.items():
                    key = MAP.get(k)
                    if not key:
                        continue
                    data[key] = v.strip() if isinstance(v, str) else v

                data["recebimento"] = to_date(data.get("recebimento"))
                data["data_entrega"] = to_date(data.get("data_entrega"))
                data["qtd_lote"] = to_int(data.get("qtd_lote"))
                data["saldo_pedido"] = to_int(data.get("saldo_pedido"))
                data["status"] = normalize_status(data.get("status"))

                existente = find_existente(data.get("op"), data.get("sequencia"), data.get("cod_produto"))
                if existente:
                    for campo, valor in data.items():
                        setattr(existente, campo, valor)
                    atualizados += 1
                else:
                    db.session.add(Operacao(**data))
                    inseridos += 1
            except Exception:
                erros += 1

        db.session.commit()
        flash(f"Importação concluída: {inseridos} inseridos, {atualizados} atualizados, {erros} erros.", "success")
        return redirect(url_for("listar"))

    return render_template_string(IMPORTAR_HTML)

# ==========================
# Healthcheck e run
# ==========================
@app.get("/health")
def health():
    return {"status": "ok"}

if __name__ == "__main__":
    print("[Flask] iniciando em http://0.0.0.0:8000 ...")
    app.run(host="0.0.0.0", port=8000, debug=True)
