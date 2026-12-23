# OpenCode Research Skills

Three complementary research skills for OpenCode and other Agent Skills-compatible
harnesses. Each skill has its own trigger, so ordinary questions stay fast while heavy
reports stay deliberate.

| Skill | Use it for | Typical trigger |
|---|---|---|
| `research` | Fast, everyday research with cited notes | "how does X work", "check the docs for Y", "compare A and B" |
| `deep-research` | Heavy, citation-verified research report with ledgers and validation scripts | explicit "deep research", "ultradeep", "exhaustive research", "full research report" |
| `github-research` | Category-wide GitHub repository discovery, scoring, and ranking | "best open-source X", "top GitHub projects for Y", "rank open source Z" |

## Install

### Skills CLI (recommended)

List the skills in the repository:

```bash
npx skills add skv-index/research-skills --list
```

Install all three globally (user-level):

```bash
npx skills add skv-index/research-skills --skill "*" -g -y
```

Drop `-g` to install only into the current project. Adjust `-a <agent>` if your agent is
not auto-detected.

### Manual install

```bash
git clone https://github.com/skv-index/research-skills.git
```

Copy the folders inside `skills/` (`research`, `deep-research`, `github-research`) into
your global skills directory (for OpenCode: `~/.agents/skills/`), or into a project's
skills directory.

## Requirements

- **research**: built-in web search plus a page reader. The skill prefers the `crw` MCP
  server (`crw_scrape`, `crw_map`, `crw_crawl`, `crw_parse_file`) and falls back to
  `webfetch`. No paid API is required.
- **deep-research**: Python 3.12 (standard library only) for the ledger and validation
  scripts; built-in web search and `crw` MCP or `webfetch` for reading sources. Optional
  HTML export uses the bundled template; optional PDF needs WeasyPrint but is not
  required. No pip packages and no paid API are required.
- **github-research**: the GitHub CLI (`gh`) installed and authenticated (`gh auth status`)
  plus Python 3.12 (standard library only). No extra API key is needed beyond `gh` auth.

## What each skill does

- **`research`** frames 3-5 sub-questions, reads 5-8 primary sources, flags
  `[single-source]` claims, treats fetched content as untrusted data, and writes one short
  cited Markdown note.
- **`deep-research`** runs an 8-phase pipeline with quick, standard, deep, and ultradeep
  modes. It keeps source, evidence, and claim ledgers, progressively writes `report.md`,
  and validates the result with bundled Python scripts before delivery. Default output:
  `~/Documents/DeepResearch/<Topic>_Research_<YYYYMMDD>/`.
- **`github-research`** runs multiple `gh search repos` queries, merges and deduplicates
  candidates, enriches the top results with `gh api`, filters archived/forks/dormant and
  list-like repos, applies a transparent 100-point rubric, and writes `report.md` plus
  machine-readable JSON. Default output:
  `~/Documents/GitHubResearch/<Category>_<YYYYMMDD>/`.

## Credits and license

MIT License. See `LICENSE` and `ATTRIBUTION.md`.

- `research` is adapted from https://github.com/mattpocock/skills (MIT).
- `deep-research` is adapted from
  https://github.com/199-biotechnologies/claude-deep-research-skill v2.3.1 (MIT as
  declared upstream); see `skills/deep-research/ATTRIBUTION.md`.
- `github-research` is original work in this repository.
