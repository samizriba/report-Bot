"""Genere workflow/ReportBot - Principal (corrigé).json : workflow unique (flux principal + alerte d'erreur).
Usage : python build_workflows.py  (puis importer le JSON dans n8n)."""
import json
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "ReportBot - Principal (corrigé).json"
DRIVE_FOLDER_ID = "14oF-f-fpYD7CIQyf4IrJVluOZgxfp1UW"
GMAIL_CRED = {"gmailOAuth2": {"id": "CFZDvW79lPMzMcCc", "name": "Gmail account"}}
DRIVE_CRED = {"googleDriveOAuth2Api": {"id": "eCDgMrGEXy6flsg4", "name": "Google Drive account"}}
PROMPT = (HERE.parent / "prompts" / "system_prompt.md").read_text(encoding="utf-8")
SCHEMA = json.loads((HERE.parent / "prompts" / "output_schema.json").read_text(encoding="utf-8"))
SCHEMA.pop("$schema", None)


def node(id_, name, type_, params, pos, version=1, **extra):
    n = {"id": id_, "name": name, "type": type_, "typeVersion": version, "position": pos, "parameters": params}
    n.update(extra)
    return n


def code(js):
    return {"mode": "runOnceForAllItems", "jsCode": js}


def if_bool(expr):
    return {"conditions": {
        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
        "conditions": [{"id": "c1", "leftValue": expr, "rightValue": "",
                        "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
        "combinator": "and"}}


# ---------------------------------------------------------------- JS des Code nodes
JS_CHECK = r"""
// Contrôle déterministe du fichier : extension + taille (< 10 Mo)
const item = $input.first();
const keys = Object.keys(item.binary || {});
const j = item.json;
const out = {
  objectif: j['Objectif'] || 'Synthèse générale des données',
  lang: (j['Langue'] || 'fr').toLowerCase().startsWith('en') ? 'en' : 'fr',
  format: (j['Format'] || 'PDF').toLowerCase().includes('latex') ? 'latex' : 'pdf',
  email: j['Email'] || '',
  ok: false, error: ''
};
if (!keys.length) { out.error = 'Aucun fichier reçu'; return [{ json: out }]; }
const bin = item.binary[keys[0]];
const buf = await this.helpers.getBinaryDataBuffer(0, keys[0]);
if (!/\.csv$/i.test(bin.fileName || '')) out.error = 'Extension invalide (CSV attendu)';
else if (buf.length > 10 * 1024 * 1024) out.error = 'Fichier > 10 Mo';
else if (buf.length < 10) out.error = 'Fichier vide';
else out.ok = true;
out.fileName = bin.fileName;
return [{ json: out, binary: { data: bin } }];
"""

JS_PROMPT = r"""
// Construit la requête Ollama. Source de vérité du prompt : prompts/system_prompt.md
const ctx = $('Contrôle fichier').first().json;
const system = __PROMPT__;
const schema = __SCHEMA__;
const attempt = $json.attempt ?? 0;
const payload = {
  objectif: ctx.objectif,
  lang: ctx.lang,
  stats: $json.stats,
};
if ($json.feedback) payload.retour_precedent = $json.feedback;
const ollamaBody = {
  model: $env.OLLAMA_MODEL || 'llama3.1:8b',
  stream: false,
  format: schema,
  options: { temperature: 0.2 },
  messages: [
    { role: 'system', content: system },
    { role: 'user', content: JSON.stringify(payload) },
  ],
};
return [{ json: { job_id: $json.job_id, stats: $json.stats, attempt, ollamaBody } }];
"""

JS_PARSE = r"""
// Extrait le JSON du LLM (tolère du texte autour). Si illisible -> narrative vide (la validation échouera).
const ctx = $('Construire prompt').first().json;
const raw = $json.message?.content ?? '';
let narrative = {};
try { narrative = JSON.parse(raw); }
catch (e) {
  const m = raw.match(/\{[\s\S]*\}/);
  try { narrative = JSON.parse(m[0]); } catch (e2) { narrative = {}; }
}
return [{ json: { job_id: ctx.job_id, stats: ctx.stats, attempt: ctx.attempt, narrative } }];
"""

JS_RETRY = r"""
// Prépare une nouvelle tentative (refus du validateur OU refus humain)
const p = $('Parser sortie').first().json;
let feedback;
if ($json.data && $json.data.approved === false) {
  feedback = "Le relecteur humain a refusé la version précédente : reformule plus simplement et vérifie chaque chiffre.";
} else {
  const bad = ($json.unknown_numbers || []).map(u => u.token).join(', ');
  const sch = ($json.schema_errors || []).join('; ');
  feedback = `Le validateur a refusé : nombres absents de stats = [${bad}] ; erreurs de schéma = [${sch}]. Ne cite que des nombres présents dans stats.`;
}
return [{ json: { job_id: p.job_id, stats: p.stats, attempt: (p.attempt || 0) + 1, feedback } }];
"""

JS_PREVIEW = r"""
const p = $('Parser sortie').first().json;
const v = $('Valider chiffres').first().json;
const n = p.narrative;
const esc = s => String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;');
let html = `<h2>${esc(n.titre)}</h2><p><b>Résumé :</b> ${esc(n.resume)}</p>`;
for (const s of n.sections || []) html += `<h3>${esc(s.titre)}</h3><p>${esc(s.texte)}</p>`;
html += '<h3>Recommandations</h3><ul>' + (n.recommandations || []).map(r => `<li>${esc(r)}</li>`).join('') + '</ul>';
html += '<h3>Limites</h3><ul>' + (n.limites || []).map(r => `<li>${esc(r)}</li>`).join('') + '</ul>';
html += `<hr><p><i>Validation automatique : ${v.checked} nombre(s) vérifié(s) dans les statistiques, aucun écart.</i></p>`;
return [{ json: { html, subject: 'ReportBot — approuver le rapport : ' + esc(n.titre) } }];
"""

js_prompt = JS_PROMPT.replace("__PROMPT__", json.dumps(PROMPT, ensure_ascii=False)).replace(
    "__SCHEMA__", json.dumps(SCHEMA, ensure_ascii=False))

CTX = "$('Contrôle fichier').first().json"
PAR = "$('Parser sortie').first().json"

nodes = [
    node("n1", "Formulaire ReportBot", "n8n-nodes-base.formTrigger", {
        "formTitle": "ReportBot — rapport automatique",
        "formDescription": "Déposez un CSV, indiquez l'objectif : vous recevez un aperçu à approuver par e-mail.",
        "formFields": {"values": [
            {"fieldLabel": "Fichier CSV", "fieldType": "file", "requiredField": True, "acceptFileTypes": ".csv", "multipleFiles": False},
            {"fieldLabel": "Objectif", "fieldType": "textarea", "requiredField": True, "placeholder": "Ex. : comprendre l'évolution des ventes"},
            {"fieldLabel": "Langue", "fieldType": "dropdown", "fieldOptions": {"values": [{"option": "fr"}, {"option": "en"}]}, "requiredField": True},
            {"fieldLabel": "Format", "fieldType": "dropdown", "fieldOptions": {"values": [{"option": "PDF"}, {"option": "LaTeX"}]}, "requiredField": True},
            {"fieldLabel": "Email", "fieldType": "email", "requiredField": True}]},
        "options": {}}, [0, 300], 2.2, webhookId="reportbot-form"),
    node("n2", "Contrôle fichier", "n8n-nodes-base.code", code(JS_CHECK), [240, 300], 2),
    node("n3", "Fichier valide ?", "n8n-nodes-base.if", if_bool("={{ $json.ok }}"), [480, 300], 2.2),
    node("n3b", "Fichier invalide", "n8n-nodes-base.stopAndError",
         {"errorMessage": "={{ 'Fichier refusé : ' + $json.error }}"}, [720, 480], 1),
    node("n4", "Analyser (Python)", "n8n-nodes-base.httpRequest", {
        "method": "POST", "url": "={{ $env.ANALYZER_URL }}/analyze", "sendBody": True,
        "contentType": "multipart-form-data",
        "bodyParameters": {"parameters": [{"parameterType": "formBinaryData", "name": "file", "inputDataFieldName": "data"}]},
        "options": {"timeout": 120000}}, [720, 300], 4.2),
    node("n5", "Construire prompt", "n8n-nodes-base.code", code(js_prompt), [960, 300], 2),
    node("n6", "LLM Ollama", "n8n-nodes-base.httpRequest", {
        "method": "POST", "url": "={{ $env.OLLAMA_URL }}/api/chat", "sendBody": True,
        "specifyBody": "json", "jsonBody": "={{ JSON.stringify($json.ollamaBody) }}",
        "options": {"timeout": 600000}}, [1200, 300], 4.2),
    node("n7", "Parser sortie", "n8n-nodes-base.code", code(JS_PARSE), [1440, 300], 2),
    node("n8", "Valider chiffres", "n8n-nodes-base.httpRequest", {
        "method": "POST", "url": "={{ $env.ANALYZER_URL }}/validate", "sendBody": True,
        "specifyBody": "json",
        "jsonBody": "={{ JSON.stringify({ narrative: $json.narrative, stats: $json.stats }) }}",
        "options": {}}, [1680, 300], 4.2),
    node("n9", "Validation OK ?", "n8n-nodes-base.if", if_bool("={{ $json.valid }}"), [1920, 300], 2.2),
    node("n10", "Préparer retry", "n8n-nodes-base.code", code(JS_RETRY), [1920, 560], 2),
    node("n11", "Reste des essais ?", "n8n-nodes-base.if",
         {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"},
                         "conditions": [{"id": "c1", "leftValue": "={{ $json.attempt }}", "rightValue": 2,
                                         "operator": {"type": "number", "operation": "lt"}}],
                         "combinator": "and"}}, [2160, 560], 2.2),
    node("n11b", "Échec après 2 essais", "n8n-nodes-base.stopAndError",
         {"errorMessage": "Le LLM n'a pas produit un rapport valide après 2 essais."}, [2400, 680], 1),
    node("n12", "Préparer aperçu", "n8n-nodes-base.code", code(JS_PREVIEW), [2160, 200], 2),
    node("n13", "Approbation par e-mail (HITL)", "n8n-nodes-base.gmail", {
        "operation": "sendAndWait", "sendTo": f"={{{{ {CTX}.email }}}}",
        "subject": "={{ $json.subject }}", "message": "={{ $json.html }}",
        "responseType": "approval",
        "approvalOptions": {"values": {"approvalType": "double", "approveLabel": "Approuver", "disapproveLabel": "Refuser"}},
        "options": {}}, [2400, 200], 2.1, credentials=GMAIL_CRED),
    node("n14", "Approuvé ?", "n8n-nodes-base.if", if_bool("={{ $json.data.approved }}"), [2640, 200], 2.2),
    node("n15", "Générer le rapport (Python)", "n8n-nodes-base.httpRequest", {
        "method": "POST", "url": "={{ $env.ANALYZER_URL }}/render", "sendBody": True,
        "specifyBody": "json",
        "jsonBody": f"={{{{ JSON.stringify({{ job_id: {PAR}.job_id, narrative: {PAR}.narrative, stats: {PAR}.stats, "
                    f"format: {CTX}.format, lang: {CTX}.lang, objective: {CTX}.objectif }}) }}}}",
        "options": {"timeout": 180000}}, [2880, 100], 4.2),
    node("n16", "Télécharger le fichier", "n8n-nodes-base.httpRequest", {
        "url": f"={{{{ $env.ANALYZER_URL }}}}/files/{{{{ $json.job_id }}}}/{{{{ {CTX}.format === 'latex' ? 'rapport.tex' : 'rapport.pdf' }}}}",
        "options": {"response": {"response": {"responseFormat": "file", "outputPropertyName": "data"}}}},
         [3120, 100], 4.2),
    node("n17", "Archiver sur Google Drive", "n8n-nodes-base.googleDrive", {
        "resource": "file", "operation": "upload", "inputDataFieldName": "data",
        "name": f"={{{{ 'rapport_' + {PAR}.job_id + ({CTX}.format === 'latex' ? '.tex' : '.pdf') }}}}",
        "driveId": {"__rl": True, "mode": "list", "value": "My Drive"},
        "folderId": {"__rl": True, "mode": "id", "value": DRIVE_FOLDER_ID}, "options": {}}, [3360, 0], 3,
         credentials=DRIVE_CRED),
    node("n18", "Envoyer le rapport final", "n8n-nodes-base.gmail", {
        "resource": "message", "operation": "send", "sendTo": f"={{{{ {CTX}.email }}}}",
        "subject": f"={{{{ 'ReportBot — rapport final : ' + {PAR}.narrative.titre }}}}",
        "message": "Veuillez trouver le rapport approuvé en pièce jointe.",
        "options": {"attachmentsUi": {"attachmentsBinary": [{"property": "data"}]}}}, [3360, 200], 2.1,
         credentials=GMAIL_CRED),
    node("e1", "Error Trigger", "n8n-nodes-base.errorTrigger", {}, [0, 800], 1),
    node("e2", "Alerte e-mail", "n8n-nodes-base.gmail", {
        "resource": "message", "operation": "send", "sendTo": "={{ $env.REPORT_RECIPIENT }}",
        "subject": "={{ 'ReportBot : échec du workflow ' + $json.workflow.name }}",
        "message": "={{ 'Nœud en erreur : ' + $json.execution.lastNodeExecuted + '<br>Message : ' + $json.execution.error.message + '<br>Exécution : ' + $json.execution.url }}",
        "options": {}}, [240, 800], 2.1, credentials=GMAIL_CRED),
]

C = lambda a, b, out=0: (a, out, b)
links = [
    ("Formulaire ReportBot", "Contrôle fichier", 0), ("Contrôle fichier", "Fichier valide ?", 0),
    ("Fichier valide ?", "Analyser (Python)", 0), ("Fichier valide ?", "Fichier invalide", 1),
    ("Analyser (Python)", "Construire prompt", 0), ("Construire prompt", "LLM Ollama", 0),
    ("LLM Ollama", "Parser sortie", 0), ("Parser sortie", "Valider chiffres", 0),
    ("Valider chiffres", "Validation OK ?", 0),
    ("Validation OK ?", "Préparer aperçu", 0), ("Validation OK ?", "Préparer retry", 1),
    ("Préparer retry", "Reste des essais ?", 0),
    ("Reste des essais ?", "Construire prompt", 0), ("Reste des essais ?", "Échec après 2 essais", 1),
    ("Préparer aperçu", "Approbation par e-mail (HITL)", 0),
    ("Approbation par e-mail (HITL)", "Approuvé ?", 0),
    ("Approuvé ?", "Générer le rapport (Python)", 0), ("Approuvé ?", "Préparer retry", 1),
    ("Générer le rapport (Python)", "Télécharger le fichier", 0),
    ("Télécharger le fichier", "Archiver sur Google Drive", 0),
    ("Télécharger le fichier", "Envoyer le rapport final", 0),
    ("Error Trigger", "Alerte e-mail", 0),
]
connections = {}
for src, dst, out in links:
    conns = connections.setdefault(src, {"main": []})["main"]
    while len(conns) <= out:
        conns.append([])
    conns[out].append({"node": dst, "type": "main", "index": 0})

main = {
    "name": "ReportBot - Principal (corrigé)",
    "nodes": nodes, "connections": connections,
    "settings": {"executionOrder": "v1", "binaryMode": "separate"},
    "meta": {"templateCredsSetupCompleted": True},
}

OUT.write_text(json.dumps(main, ensure_ascii=False, indent=2), encoding="utf-8")
print("ok", len(nodes), "noeuds ->", OUT.name)
