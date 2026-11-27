# ReportBot

Génération automatique de rapports à partir d'un fichier CSV : l'utilisateur dépose ses données et un objectif, reçoit un aperçu à approuver par e-mail, puis le rapport final (PDF ou LaTeX) par e-mail et sur Google Drive.

Ramène 2 à 4 h de travail (statistiques, graphiques, rédaction, mise en page) à environ 5 minutes, relecture humaine comprise.

## Principe

> Les chiffres sont calculés en Python, sans IA. Le LLM ne fait que rédiger. Un validateur vérifie ensuite que chaque nombre cité existe dans les statistiques calculées.

```
Formulaire n8n ─▶ Contrôle du fichier ─▶ Analyse Python (pandas)
                                              │ stats JSON
                                              ▼
                              LLM Ollama (rédaction JSON structuré)
                                              │
                                              ▼
                        Validateur de chiffres ──refus──▶ nouvel essai (max 2)
                                              │ OK
                                              ▼
                  E-mail « Approuver ? » (Gmail Send and Wait)
                          │ approuvé                │ refusé ─▶ nouvel essai
                          ▼
                 Rendu PDF / LaTeX ─▶ Google Drive + e-mail final
```

Un `Error Trigger` envoie une alerte e-mail si le workflow échoue.

## Structure

```
reportbot/
├── analyzer/          Service Python (FastAPI) : analyse, validation, rendu
│   ├── app.py         Endpoints /analyze /validate /render /files /health
│   ├── analysis.py    Profilage, statistiques, corrélations, graphiques
│   ├── validator.py   Vérification des nombres cités par le LLM
│   └── templates/     Gabarits Jinja2 (HTML→PDF, LaTeX)
├── prompts/           Prompt système et schéma JSON de sortie du LLM
├── workflow/          Workflow n8n (JSON) et script qui le génère
├── samples/           Jeux de données d'exemple
├── docker-compose.yml n8n + analyseur (+ Ollama optionnel)
└── .env.example       Variables d'environnement à copier en .env
```

## Prérequis

- Docker et Docker Compose
- [Ollama](https://ollama.com) installé sur la machine, avec un modèle (ex. `ollama pull llama3.1:8b`)
- Un compte Google (Gmail et Google Drive) pour les credentials OAuth2 de n8n

## Installation

```bash
cd reportbot
cp .env.example .env      # puis éditer les valeurs
docker compose up -d --build
```

Variables principales (`.env`) :

| Variable | Rôle |
|---|---|
| `OLLAMA_URL` | Adresse d'Ollama (défaut : `http://host.docker.internal:11434`) |
| `OLLAMA_MODEL` | Modèle utilisé (ex. `llama3.1:8b`) |
| `REPORT_RECIPIENT` | Destinataire des alertes d'erreur |
| `N8N_WEBHOOK_URL` | URL publique de n8n, nécessaire pour le bouton « Approuver » du mail |
| `MAX_UPLOAD_MB` | Taille maximale du CSV (défaut : 10) |

Services : n8n sur http://localhost:5678, analyseur sur http://localhost:8000 (`/health`).

Ollama dans Docker (lent sans GPU) : `docker compose --profile ollama up -d`, puis `OLLAMA_URL=http://ollama:11434`.

## Configuration de n8n

1. Importer `reportbot/workflow/ReportBot - Principal (corrigé).json` (*Import from file*).
2. Créer les credentials Google OAuth2 et les associer aux nœuds :
   - Gmail : `Approbation par e-mail (HITL)`, `Envoyer le rapport final`, `Alerte e-mail`
   - Google Drive : `Archiver sur Google Drive` (choisir son propre dossier de destination)
3. Dans les *Settings* du workflow, mettre **Error Workflow** sur le workflow lui-même.
4. Activer le workflow, puis ouvrir l'URL du formulaire.

Les identifiants de credentials et l'ID du dossier Drive présents dans le JSON sont ceux de l'auteur : à remplacer par les vôtres.

## Utilisation

Dans le formulaire : CSV, objectif (ex. « comprendre l'évolution des ventes »), langue (`fr`/`en`), format (`PDF`/`LaTeX`), e-mail. Vous recevez l'aperçu, cliquez sur **Approuver** (ou **Refuser** pour une nouvelle rédaction), puis le rapport arrive par e-mail et sur Drive.

Jeux de test : `reportbot/samples/` et `reportbot/ventes_test.csv`, `reportbot/etudiants_test.csv`.

## Régénérer le workflow

```bash
python reportbot/workflow/build_workflows.py
```

Le script reconstruit le JSON depuis `prompts/system_prompt.md` et `prompts/output_schema.json`. Modifier le prompt puis relancer le script plutôt qu'éditer le JSON à la main.

## Sécurité

- `.env`, `credentials.txt` et `blocnote1.txt` ne sont pas versionnés (voir `.gitignore`). Ne jamais les publier.
- Le LLM est local (Ollama) : les données ne quittent pas la machine, hormis l'envoi des e-mails et l'archivage Drive.
