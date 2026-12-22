# Commercial Trash Quarantine List (W1 packaging)

Scope: legacy/research trees and root-level files excluded from the single
`betelgeuze-md-product` wheel and `Dockerfile.product`. Nothing is deleted by
this task. Sizes below were measured with `du -sh` on 2026-12-22 in this
worktree; the product wheel contains none of these paths.

| Path | Kind | Size | Disposition |
|---|---|---:|---|
| `casp17/` | research submissions | 2.4G | quarantine / archive |
| `tools/` | legacy ops + build scripts | 51M | quarantine (incl. build helpers no longer copied) |
| `benchmarks/` | historical benchmark data | 8.4M | quarantine |
| `betelgeuze_engine/` (v1) | legacy engine | 1.6M | quarantine (keep `betelgeuze_engine_v2/`) |
| `core/` | legacy contracts/runtime | 372K | quarantine |
| `betelgeuze_cameo/` | legacy CAMEO CLI | 264K | quarantine |
| `betelgeuze_ai_md/` | legacy AI-MD surface | 204K | quarantine |
| `betelgeuze_cleanup/` | legacy cleanup CLI | 20K | quarantine |
| `rust_engine/` (v1) | legacy Rust engine | 144K | quarantine |
| `run_refinement.py` | root ghost script | 4.0K | quarantine |
| `run_validation.py` | root ghost script | 12K | quarantine |
| `train_router.py` | root ghost script | 4.0K | quarantine |
| `구현` (root file) | untracked-looking note | 8.0K | review then quarantine |

Safe archive/delete commands (dry-run first; do **not** run as part of W1):

```bash
# archive to an external path, then optionally delete after review
tar -czf /tmp/betelgeuze-trash-$(date +%Y%m%d).tgz \
  casp17 tools benchmarks betelgeuze_engine core betelgeuze_cameo \
  betelgeuze_ai_md betelgeuze_cleanup rust_engine \
  run_refinement.py run_validation.py train_router.py 구현
# only after verifying the tarball: git rm -r <paths from the table>
```

Shipped in the product wheel: `betelgeuze_app/`, `betelgeuze_engine_v2/`,
`betelgeuze_product/`, `api/`, `config/product_capability_matrix.yaml`
(plus `config*` package data), and `viewer/` static assets
(`index.html`, `app.js`, `style.css`, `vendor/**`).

Notable scope gap (not editable in this task's file ownership): root
`.dockerignore` does not allow `betelgeuze_app/` or `viewer/`, so a real
`docker build -f Dockerfile.product` will fail to COPY them until the lead
adds those whitelist entries. Wheel packaging and clean-venv install are
unaffected.
