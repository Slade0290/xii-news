#!/usr/bin/env python3
"""XII News : publie l'édition du jour sur Instagram avec l'API officielle (connexion Instagram).

Usage : python3 scripts/publish.py <dossier_visuels> <url_publique_du_dossier> <AAAA-MM-JJ>

Variables d'environnement :
  IG_ACCESS_TOKEN  jeton Instagram (obligatoire pour publier ; sans lui, simple essai à blanc)
  DRY_RUN=1        vérifie tout sans rien publier
  FORCE=1          republie même si l'édition est marquée comme déjà publiée
  PHASE            "post" = carrousel + commentaire seulement, "stories" = les 12 stories seulement,
                   vide = tout d'un coup. Les stories partent environ une heure après le post,
                   pour laisser se libérer le quota d'appels Meta.
  IG_API_VERSION   version de l'API, ex. v23.0 (facultatif ; v23.0 par défaut côté Facebook)
  IG_USER_ID       identifiant du compte Instagram (facultatif, trouvé automatiquement)

Deux sortes de jetons sont acceptées :
  - jeton « connexion Instagram » (commence par IGAA) -> graph.instagram.com
  - jeton Meta « connexion unifiée » ou « connexion Facebook » (utilisateur système, utilisateur
    ou Page) -> graph.facebook.com ; le compte Instagram est retrouvé via la Page liée.

Ordre : le carrousel d'abord (sommaire + 12 infos), puis les 12 stories.
Pour ménager le quota Meta, on ne vérifie plus chaque image une par une : on laisse à
Instagram le temps de les traiter, puis on publie en réessayant si ce n'est pas prêt.
L'avancement est noté dans published/<date>.json après chaque étape : si le robot s'arrête
en route, le relancer reprend là où il s'était arrêté, sans rien publier deux fois.
"""
import json, os, sys, time
import requests

TOKEN = os.environ.get("IG_ACCESS_TOKEN", "").strip()
DRY = os.environ.get("DRY_RUN") == "1" or not TOKEN
FORCE = os.environ.get("FORCE") == "1"
VER = os.environ.get("IG_API_VERSION", "").strip()
IG_LOGIN = TOKEN.startswith("IGA")
if IG_LOGIN:
    API = "https://graph.instagram.com/" + (VER + "/" if VER else "")
else:
    API = "https://graph.facebook.com/" + (VER or "v23.0") + "/"
FIXED_ID = os.environ.get("IG_USER_ID", "").strip()
PHASE = os.environ.get("PHASE", "").strip().lower()
CALLS = 0  # nombre d'appels à l'API Instagram pendant ce passage


class IGError(Exception):
    pass


RATE_CODES = (4, 17, 32, 613)       # quotas d'appels Meta (app, utilisateur, page) : ils se libèrent sur une heure glissante
RATE_WAITS = [60, 180, 300, 600]     # attentes (s) quand un quota est atteint, environ 19 min au total
TRANSIENT_WAITS = [10, 20, 30, 40]   # attentes (s) pour les autres erreurs passagères


def call(method, path, **params):
    global CALLS
    params["access_token"] = TOKEN
    for attempt in range(len(RATE_WAITS) + 1):
        rate = False
        CALLS += 1
        try:
            r = requests.request(method, API + path, params=params if method == "GET" else None,
                                 data=params if method == "POST" else None, timeout=60)
        except requests.RequestException as e:
            err = str(e)
        else:
            body = r.json() if r.content else {}
            if r.ok and "error" not in body:
                return body
            e = body.get("error", {})
            err = f"{r.status_code} {e.get('type', '')} code={e.get('code')} {e.get('message', r.text[:300])}"
            rate = e.get("code") in RATE_CODES
            transient = rate or r.status_code >= 500 or e.get("is_transient") or e.get("code") in (1, 2)
            if not transient:
                raise IGError(err)
        if attempt >= len(RATE_WAITS):
            break
        wait = RATE_WAITS[attempt] if rate else TRANSIENT_WAITS[attempt]
        kind = "quota d'appels Meta atteint" if rate else "erreur passagère"
        print(f"  {kind} ({err}), nouvel essai dans {wait} s")
        time.sleep(wait)
    raise IGError(err)


def find_account():
    """Renvoie (identifiant Instagram, @nom) quel que soit le type de jeton."""
    if FIXED_ID:
        info = call("GET", FIXED_ID, fields="username")
        return FIXED_ID, info.get("username", "?")
    if IG_LOGIN:
        me = call("GET", "me", fields="user_id,username")
        return me.get("user_id") or me.get("id"), me.get("username")
    # Jeton de Page : la Page elle-même porte le compte Instagram
    try:
        me = call("GET", "me", fields="instagram_business_account{id,username}")
        acc = me.get("instagram_business_account")
        if acc:
            return acc["id"], acc.get("username")
    except IGError:
        pass
    # Jeton utilisateur ou utilisateur système : on parcourt ses Pages
    pages = call("GET", "me/accounts", fields="name,instagram_business_account{id,username}").get("data", [])
    for pg in pages:
        acc = pg.get("instagram_business_account")
        if acc:
            return acc["id"], acc.get("username")
    raise IGError("aucun compte Instagram professionnel trouvé avec ce jeton. Vérifie que @xii.news est bien "
                  "relié (Page Facebook ou portefeuille business) et que les autorisations de publication sont accordées.")


def publish_container(ig_id, container_id, label):
    """Publie un conteneur ; s'il n'est pas encore prêt, attend et réessaie (sans sonder son statut)."""
    last = ""
    for _ in range(8):
        try:
            return call("POST", f"{ig_id}/media_publish", creation_id=container_id)["id"]
        except IGError as e:
            last = str(e)
            low = last.lower()
            if "9007" in last or "not ready" in low or "not available" in low or "2207027" in last:
                time.sleep(15)
                continue
            raise IGError(f"{label} : {last}")
    raise IGError(f"{label} : toujours pas prête après 2 minutes ({last})")


def main():
    folder, base_url, date = sys.argv[1], sys.argv[2].rstrip("/"), sys.argv[3]
    man = json.load(open(os.path.join(folder, "manifest.json"), encoding="utf-8"))
    os.makedirs("published", exist_ok=True)
    state_path = os.path.join("published", f"{date}.json")
    state = json.load(open(state_path)) if os.path.exists(state_path) else {}
    if FORCE:
        state = {}
    if state.get("done"):
        print(f"Édition {date} déjà publiée ({state.get('permalink', '')}). Rien à faire. Utilise FORCE pour republier.")
        return
    do_post = PHASE in ("", "post")
    do_stories = PHASE in ("", "stories")
    if not do_stories and state.get("post_done"):
        print(f"Post du {date} déjà publié ({state.get('permalink', '')}). Les stories partent au passage suivant.")
        return

    def save():
        json.dump(state, open(state_path, "w"), indent=1)

    url = lambda f: f"{base_url}/{f}"
    files = (man["carousel"] if do_post else []) + (man["stories"] if do_stories else [])
    print(f"Édition {date} (phase : {PHASE or 'tout'}) : {len(files)} images à publier")
    for f in files:
        r = requests.head(url(f), timeout=30, allow_redirects=True)
        if r.status_code != 200:
            raise IGError(f"image introuvable en ligne : {url(f)} (HTTP {r.status_code})")
    print("Toutes les images sont en ligne.")

    if DRY:
        why = "DRY_RUN=1" if TOKEN else "aucun jeton IG_ACCESS_TOKEN configuré"
        if TOKEN:
            _, uname = find_account()
            print(f"Jeton valide : connecté au compte @{uname}.")
        print(f"ESSAI À BLANC ({why}) : rien n'est publié.")
        print("Légende :\n" + man["caption"])
        return

    ig_id, uname = find_account()
    print(f"Compte : @{uname} ({ig_id})")

    try:
        # 1) carrousel
        if do_post and not state.get("carousel_id"):
            children = []
            for i, f in enumerate(man["carousel"], 1):
                c = call("POST", f"{ig_id}/media", image_url=url(f), is_carousel_item="true")["id"]
                children.append(c)
                print(f"  image {i}/{len(man['carousel'])} envoyée")
            time.sleep(20)  # le temps qu'Instagram traite les images, sans les sonder une par une
            parent = None
            for attempt in range(4):
                try:
                    parent = call("POST", f"{ig_id}/media", media_type="CAROUSEL", children=",".join(children),
                                  caption=man["caption"])["id"]
                    break
                except IGError as e:
                    if attempt == 3:
                        raise IGError(f"assemblage du carrousel refusé : {e}")
                    print(f"  carrousel pas encore prêt ({e}), nouvel essai dans 20 s")
                    time.sleep(20)
            time.sleep(10)
            state["carousel_id"] = publish_container(ig_id, parent, "le carrousel")
            save()
            try:
                state["permalink"] = call("GET", state["carousel_id"], fields="permalink").get("permalink", "")
            except IGError:
                pass
            save()
            print(f"Carrousel publié : {state.get('permalink', state['carousel_id'])}")
        elif do_post:
            print("Carrousel déjà publié.")

        # 1 bis) liens des sources en commentaire sous le post
        if do_post and state.get("carousel_id") and not state.get("comments_done"):
            for i, msg in enumerate(man.get("comments", []), 1):
                try:
                    call("POST", f"{state['carousel_id']}/comments", message=msg)
                    print(f"  commentaire des sources {i} publié")
                except IGError as e:
                    print(f"::warning::Commentaire des sources non publié : {e}")
                    break
            state["comments_done"] = True
            save()
        if do_post and state.get("carousel_id"):
            state["post_done"] = True
            save()

        # 2) stories
        if do_stories:
            done = state.setdefault("stories", [])
            for i, f in enumerate(man["stories"]):
                if i < len(done):
                    continue
                c = call("POST", f"{ig_id}/media", media_type="STORIES", image_url=url(f))["id"]
                time.sleep(12)  # traitement de l'image, sans sonder son statut
                done.append(publish_container(ig_id, c, f"la story {i + 1}"))
                save()
                print(f"  story {i + 1}/{len(man['stories'])} publiée")
                time.sleep(3)
            state["done"] = True
            state["published_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            save()
            print(f"Terminé : stories publiées sur @{uname}.")
    except IGError as e:
        state["last_error"] = f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {e}"
        save()
        raise
    finally:
        print(f"Appels à l'API Instagram pendant ce passage : {CALLS}")


if __name__ == "__main__":
    try:
        main()
    except IGError as e:
        # ::error:: fait apparaître le vrai motif dans le résumé du robot sur GitHub
        print(f"::error title=Échec de la publication::{e}")
        sys.exit(1)
    except Exception as e:
        print(f"::error title=Erreur inattendue::{type(e).__name__} : {e}")
        raise
