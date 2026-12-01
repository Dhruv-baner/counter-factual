# Counterfactual

Did the policy work, and how sure are we? A small tool that estimates what a policy changed, tests whether a hidden trend could explain the result, and says plainly when the evidence is too weak to call.

Every number on the website comes from the Python engine in `engine/`. The site is plain HTML, CSS and JavaScript with no build step, plus one small Python service for the "Try your own data" tab.

## What is in this folder
| Path | What it is |
|---|---|
| `public/` | The website: `index.html`, `styles.css`, `app.js`, `data.json` (results from the engine), `sample_panel.csv` (a simulated file to try) and `fonts/`. Vercel serves this folder directly |
| `app.py` | The upload service: a small FastAPI app that Vercel detects and runs as a Python function |
| `requirements.txt`, `wheels/`, `.python-version` | Setup for that service: pinned dependencies, two tiny stand-in packages, and the Python version |
| `engine/` | The Python engine, its tests, the validation results and the method notes (`engine/README.md`) |
| `tools/tell_lint.py` | Checks the website for common marks of a generated page |

## Run the checks
```
pip install -r engine/requirements-dev.txt   # run from this folder: the stand-in wheels are referenced by relative path
cd engine && pytest -q                       # 52 engine tests
cd .. && python tools/tell_lint.py public    # design lint
```

## Change the results
```
cd engine
python export_data.py 3008        # rebuilds ../public/data.json (3008 is the seed of the simulated example)
python make_readme.py             # rebuilds engine/README.md from the same files
```

## Preview locally (optional)
```
python tools/dev_server.py 8000   # serves the site and the upload service together
```
Then open http://localhost:8000.

## After you publish
Open `public/app.js` and set `REPO_URL` at the top to this repository's address so the footer links to it. Leave `API_URL` empty: the upload service lives on the same site.

If the service ever fails to deploy, delete `app.py`, `requirements.txt`, `wheels/` and `.python-version`, set the Vercel Framework Preset to Other, and redeploy. The site then deploys as plain files from `public/`, the upload tab says the service is not available, and the two examples keep working.
