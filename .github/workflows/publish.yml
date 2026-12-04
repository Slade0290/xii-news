name: Publier XII News

# Deux passages par jour, pour ménager le quota d'appels Meta :
#   1) dès que l'édition du jour (daily/AAAA-MM-JJ.json) arrive sur main : le carrousel + le commentaire des sources ;
#   2) vers 9 h 37 (heure de Paris en hiver, 10 h 37 en été) : les 12 stories, si le post du jour est bien parti.
# On peut aussi le lancer à la main depuis l'onglet Actions (bouton « Run workflow »).
on:
  push:
    branches: [main]
    paths: ["daily/*.json", "examples/*.json"]
  schedule:
    - cron: "37 8 * * *"
  workflow_dispatch:
    inputs:
      phase:
        description: "Quoi publier"
        type: choice
        options: [tout, post, stories]
        default: tout
      date:
        description: "Date de l'édition (AAAA-MM-JJ). Vide = la plus récente. « exemple » = édition de test."
        required: false
      dry_run:
        description: "Essai à blanc : tout vérifier sans publier"
        type: boolean
        default: false
      force:
        description: "Republier même si l'édition est déjà marquée publiée"
        type: boolean
        default: false

permissions:
  contents: write

concurrency:
  group: publish-instagram
  cancel-in-progress: false

jobs:
  publish:
    runs-on: ubuntu-latest
    timeout-minutes: 60
    steps:
      - uses: actions/checkout@v5
        with:
          fetch-depth: 2

      - uses: actions/setup-python@v6
        with:
          python-version: "3.12"

      - name: Installer les dépendances
        run: pip install pillow==11.0.0 requests==2.32.3

      - name: Trouver l'édition à publier
        id: pick
        run: |
          D="${{ inputs.date }}"
          PHASE="${{ inputs.phase }}"
          [ "$PHASE" = "tout" ] && PHASE=""
          if [ "${{ github.event_name }}" = "push" ]; then PHASE=post; fi
          if [ "${{ github.event_name }}" = "schedule" ]; then
            PHASE=stories
            D=$(TZ=Europe/Paris date +%F)
            S="published/$D.json"
            if [ ! -f "daily/$D.json" ] || [ ! -f "$S" ] || ! grep -q '"post_done": true' "$S" || grep -q '"done": true' "$S"; then
              echo "Rien à faire pour les stories du $D (pas d'édition, post pas encore publié, ou déjà terminé)."
              echo "skip=1" >> "$GITHUB_OUTPUT"
              exit 0
            fi
          fi
          echo "phase=$PHASE" >> "$GITHUB_OUTPUT"
          if [ -z "$D" ] && git diff --name-only --diff-filter=AM HEAD~1 HEAD -- 'examples/*.json' 2>/dev/null | grep -q .; then
            D=exemple
          fi
          if [ "$D" = "exemple" ]; then
            F=examples/exemple.json
          else
            if [ -z "$D" ]; then
              F=$(git diff --name-only --diff-filter=AM HEAD~1 HEAD -- 'daily/*.json' 2>/dev/null | sort | tail -1)
              [ -z "$F" ] && F=$(ls daily/*.json 2>/dev/null | sort | tail -1)
              D=$(basename "$F" .json)
            fi
            F="daily/$D.json"
          fi
          [ -f "$F" ] || { echo "::error::$F introuvable"; exit 1; }
          echo "date=$D" >> "$GITHUB_OUTPUT"
          echo "file=$F" >> "$GITHUB_OUTPUT"
          echo "Édition : $D ($F)"

      - name: Fabriquer les visuels
        if: steps.pick.outputs.skip != '1'
        run: python scripts/render.py "${{ steps.pick.outputs.file }}" out brand/xii.jpg

      - name: Mettre les images en ligne (branche media)
        if: steps.pick.outputs.skip != '1'
        id: host
        run: |
          D="${{ steps.pick.outputs.date }}"
          rm -rf /tmp/media && mkdir -p "/tmp/media/$D" && cp out/* "/tmp/media/$D/"
          cd /tmp/media
          git init -q -b media
          git config user.name "xii-news-bot"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git add . && git commit -qm "Images du $D"
          git push -qf "https://x-access-token:${{ secrets.GITHUB_TOKEN }}@github.com/${{ github.repository }}.git" media
          echo "sha=$(git rev-parse HEAD)" >> "$GITHUB_OUTPUT"

      - name: Publier sur Instagram
        if: steps.pick.outputs.skip != '1'
        env:
          IG_ACCESS_TOKEN: ${{ secrets.IG_ACCESS_TOKEN }}
          IG_API_VERSION: ${{ vars.IG_API_VERSION }}
          IG_USER_ID: ${{ vars.IG_USER_ID }}
          DRY_RUN: ${{ (inputs.dry_run || steps.pick.outputs.date == 'exemple') && '1' || '' }}
          FORCE: ${{ inputs.force && '1' || '' }}
          PHASE: ${{ steps.pick.outputs.phase }}
        run: |
          python scripts/publish.py out \
            "https://raw.githubusercontent.com/${{ github.repository }}/${{ steps.host.outputs.sha }}/${{ steps.pick.outputs.date }}" \
            "${{ steps.pick.outputs.date }}"

      - name: Noter l'avancement
        if: always()
        run: |
          [ -n "$(git status --porcelain published)" ] || exit 0
          git config user.name "xii-news-bot"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git add published && git commit -qm "Publication du ${{ steps.pick.outputs.date }}"
          for i in 1 2 3 4 5; do
            git pull -q --rebase origin main && git push -q origin HEAD:main && { echo "Avancement enregistré dans published/."; exit 0; }
            echo "Envoi de l'avancement raté (essai $i), nouvel essai dans 10 s"; sleep 10
          done
          echo "::error title=Avancement non enregistré::impossible d'écrire published/${{ steps.pick.outputs.date }}.json sur main"
          exit 1
