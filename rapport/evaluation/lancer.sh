#!/bin/sh
# Lance les mesures (Git Bash, services démarrés). 120 s au plus par étape ; résultats partiels conservés.
cd "$(dirname "$0")" || exit 1
export MSYS_NO_PATHCONV=1
mkdir -p mesures
etape() {
  docker exec -i -w /app -e PYTHONPATH=/app -e PYTHONDONTWRITEBYTECODE=1 pfa-tourisme-api-1 \
    timeout 120 python - "$1" "$(cat jeu_or.json)" < evaluer.py > "mesures/$1.jsonl" 2> "mesures/$1.err"
  echo "$1 : code $?, $(wc -l < "mesures/$1.jsonl") lignes"
}
sha256sum PROTOCOLE.md jeu_or.json evaluer.py > mesures/empreintes.txt
date -u +"debut %Y-%m-%dT%H:%M:%SZ" >> mesures/empreintes.txt
etape pertinence & etape itineraires & wait
etape contraintes
etape latence
date -u +"fin %Y-%m-%dT%H:%M:%SZ" >> mesures/empreintes.txt
