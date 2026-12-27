# A2H · Démarrage rapide pour les agents

[中文](AGENTS.md) | [English](AGENTS.en.md) | [Français](AGENTS.fr.md) | [Deutsch](AGENTS.de.md) | [日本語](AGENTS.ja.md)

Ce document sert de point d'entrée au dépôt pour les agents de programmation tels que Claude Code et Codex. Objectif : permettre d'installer ce dépôt, de vérifier l'environnement de référence et d'effectuer les modifications et vérifications demandées dans une issue GitHub, sans explication humaine supplémentaire.

## Contraintes d'ingénierie strictes (par défaut)

1. **Haute cohésion** : un module n'a qu'une seule raison de changer ; si un nouveau fichier dépasse 500 lignes ou mélange encodage/validation/IO, le découper d'abord.
2. **Faible couplage** : le cœur du protocole ne doit pas importer d'adaptateur CLI/HTTP/stockage/transport ; les dépendances doivent être unidirectionnelles et acycliques.
3. **Interfaces étroites** : privé par défaut ; les exports publics ne conservent que le minimum nécessaire aux appelants, et `__all__` est figé par un snapshot de test.
4. **Implémentation profonde** : la logique complexe reste interne ; n'exposer qu'une façade à sémantique unique et facile à tester.
5. **Source unique de vérité** : la spécification/Schema pilote la documentation et le code ; toute définition dupliquée doit avoir un test de cohérence automatique.
6. **Frontière fail-closed** : valider d'abord les entrées externes ; refuser systématiquement les valeurs inconnues, les signatures invalides, les éléments expirés/rejoués ; fixer des limites de ressources.
7. **Tests d'abord** : pour modifier un comportement, écrire d'abord un test en échec, puis implémenter, et enfin exécuter `sh scripts/check` pour la validation complète ; ne pas régresser la compatibilité v0.1/M1/v0.2.

Pour l'explication complète et le tableau de dette actuel, voir [`docs/engineering-principles.md`](docs/engineering-principles.md).

- Dépôt : `https://github.com/WangYuBo/a2h-protocol.git`
- Branche par défaut : `main`
- Conventions propres au projet : lire également [`CLAUDE.md`](CLAUDE.md)
- Spécification du protocole : [`docs/protocol.md`](docs/protocol.md) (traduction de référence en anglais : [`docs/protocol.en.md`](docs/protocol.en.md)) ; brouillon v0.2 : [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md)
- Flux M1 hors ligne en connexion directe : [`docs/m1.md`](docs/m1.md), [`docs/decisions/m1.md`](docs/decisions/m1.md)

## 1. Prérequis

- Python 3.12+
- [`uv`](https://docs.astral.sh/uv/)
- Node.js 24 et npm
- Optionnel : CLI `gh` (pour lire et manipuler les issues GitHub)

Ce dépôt n'est pas encore publié sur PyPI ni sur npm ; installez-le et exécutez-le directement depuis les sources.

## 2. Récupérer le dépôt et installer les dépendances

```sh
git clone https://github.com/WangYuBo/a2h-protocol.git
cd a2h-protocol

# 如需在独立分支工作（把 <BRANCH> 换成具体分支名）
git switch -c <BRANCH>

uv sync --frozen
npm ci
```

Si le répertoire courant est déjà dans le dépôt, exécutez d'abord `git status`, conservez les modifications non validées existantes et ne les abandonnez pas à la légère.

## 3. Documents à lire impérativement

À lire au minimum :

1. [`README.fr.md`](README.fr.md) : objectifs du projet, commandes et structure du dépôt ;
2. [`CLAUDE.md`](CLAUDE.md) : conventions de modification, codes d'erreur et contraintes de licence ;
3. [`docs/protocol.md`](docs/protocol.md) : le texte normatif de base de la v0.1 (les exigences normatives font foi) ;
4. [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md) : le brouillon v0.2 (transcripts signés, liste de confiance et reçus d'autorisation vérifiables) ;
5. [`docs/m1.md`](docs/m1.md) et [`docs/decisions/m1.md`](docs/decisions/m1.md) : flux M1 hors ligne en connexion directe et interfaces gelées ;
6. [`docs/roadmap.md`](docs/roadmap.md) : éléments terminés, périmètre actuel et questions à trancher ;
7. Autres documents liés à la tâche : `docs/architecture.md`, `docs/threat-model.md`, `docs/meta-review.md`, `docs/research/2026-12-agent-protocols.md`.

## 4. Commandes de validation de référence

Après l'installation des dépendances, exécutez d'abord les commandes suivantes pour confirmer que l'environnement fonctionne avant de commencer les modifications :

```sh
npm run typecheck
npm test
uv run --offline python -m unittest discover -s tests
uv run --offline python conformance/m1/terminal.py
uv run --offline a2h validate examples/happy-path.jsonl
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
```

Il est aussi possible d'exécuter directement `sh scripts/check` : il agrège les tests Python, les vérifications TypeScript, l'acceptation du terminal M1, la validation des exemples et la vérification des liens relatifs Markdown.

Compléments facultatifs :

```sh
uv run --offline a2h validate examples/minimal-path.jsonl
uv run --offline a2h validate examples/multi-session.jsonl
npm run demo
```

## 5. Conventions de modification (résumé ; règles complètes dans `CLAUDE.md`)

- La documentation est rédigée en chinois ; le code et les identifiants sont en anglais.
- En cas de modification du format de fil, mettre à jour simultanément `schemas/`, `src/a2h/session.py`, `docs/protocol.md`, `docs/architecture.md` et les tests.
- En cas de modification des règles de divulgation, vérifier `CONTACT_NAMESPACE` / `HUMAN_ONLY_NAMESPACES`, la section 6 de `docs/protocol.md` et `docs/threat-model.md` ; tout nouveau code d'erreur doit avoir un test.
- En cas de modification d'une session d'exemple, modifier `src/a2h/demo.py` et synchroniser les fichiers d'exemple ; `examples/happy-path.jsonl` doit correspondre à la sortie de `a2h demo --jsonl`.
- En cas d'ajout d'un type de message, synchroniser le payload schema, `constants.MESSAGE_TYPES`, le validateur, la documentation et les tests.
- Les tests utilisent la bibliothèque standard `unittest` ; ne pas introduire `pytest`.
- Les codes d'erreur existants font partie des assertions de test (`ProtocolError.code`) ; consulter `tests/test_protocol.py` avant toute modification.
- Ne pas modifier ni remplacer `LICENSE` sans autorisation explicite, et ne pas faire de `git push` vers le dépôt distant.
- Ne pas modifier la sémantique du protocole `a2h/0.1` ou M1 ni les attentes des tests existants, sauf demande explicite de l'issue.

## 6. Processus de traitement d'une issue GitHub

1. Lire l'issue dans son intégralité et lister les critères d'acceptation, les non-objectifs et les fichiers concernés :
   ```sh
   gh issue view <ISSUE_NUMBER> --repo WangYuBo/a2h-protocol
   ```
   ou ouvrir `https://github.com/WangYuBo/a2h-protocol/issues/<ISSUE_NUMBER>`.
2. Avant toute modification, confirmer que les commandes de validation de référence réussissent.
3. Implémenter conformément aux conventions du dépôt ; ne modifier que les fichiers liés à la tâche et ne pas refactoriser de code sans rapport au passage.
4. Une fois terminé, réexécuter les tests concernés et les commandes de validation de référence.
5. Rendre compte : fichiers modifiés, résumé de l'implémentation, preuve pour chaque critère d'acceptation, résultats des tests, points non résolus.

## 7. Modèle de prompt prêt à copier (chinois)

Remettez le bloc ci-dessous dans son intégralité à un agent tel que Claude Code ou Codex ; remplacez simplement `<ISSUE_NUMBER>` et `<BRANCH>` :

```text
你要在一个干净的本地工作区完成 A2H 协议仓库的安装、基线验证，并解决 GitHub issue #<ISSUE_NUMBER>：
https://github.com/WangYuBo/a2h-protocol/issues/<ISSUE_NUMBER>

仓库：https://github.com/WangYuBo/a2h-protocol.git
默认分支：main

步骤：
1. 若当前目录不是该仓库，执行：
   git clone https://github.com/WangYuBo/a2h-protocol.git
   cd a2h-protocol
   git switch -c <BRANCH>
   如果当前已在仓库中，先执行 git status，保留已有未提交改动，不要随意丢弃。
2. 阅读 AGENTS.md、CLAUDE.md、README.md、docs/m1.md、docs/decisions/m1.md、docs/protocol.md、docs/protocol-v0.2.md、docs/roadmap.md，了解仓库结构、验收命令和修改约定。
3. 安装依赖并确认基线环境通过：
   npm ci
   npm run typecheck
   npm test
   uv sync --frozen
   uv run --offline python -m unittest discover -s tests
   uv run --offline python conformance/m1/terminal.py
   uv run --offline a2h validate examples/happy-path.jsonl
   uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
4. 执行 `gh issue view <ISSUE_NUMBER> --repo WangYuBo/a2h-protocol` 读取 issue 全文，列出验收标准与非目标。
5. 按 issue 要求实现修改：
   - 文档用中文，代码与标识符用英文；
   - 测试使用标准库 unittest，不引入 pytest；
   - 不改变 a2h/0.1 或 M1 的协议语义与现有测试预期；
   - 改线格式/披露规则/示例/消息类型时同步更新 schema、校验器、文档和测试。
6. 完成后重新运行受影响测试及基线验收命令，报告：改动文件、实现摘要、每条验收标准的对应证据、测试结果与未解决问题。

约束：
- 除非我明确要求，不要自动 git push 或创建 PR；
- 未经明确许可不要修改或更换 LICENSE；
- 遇到需要产品决策的歧义先停下来问我。
```

## 8. Modèle de prompt prêt à copier (anglais)

```text
Set up the A2H protocol repository in a clean workspace, verify the baseline, and resolve GitHub issue #<ISSUE_NUMBER>:
https://github.com/WangYuBo/a2h-protocol/issues/<ISSUE_NUMBER>

Repository: https://github.com/WangYuBo/a2h-protocol.git
Default branch: main

Steps:
1. If you are not already in the repository, run:
   git clone https://github.com/WangYuBo/a2h-protocol.git
   cd a2h-protocol
   git switch -c <BRANCH>
   If you are already in the repository, run git status first and preserve any uncommitted changes.
2. Read AGENTS.md, CLAUDE.md, README.md, docs/m1.md, docs/decisions/m1.md, docs/protocol.md, docs/protocol-v0.2.md, and docs/roadmap.md to learn the structure, validation commands, and modification conventions.
3. Install dependencies and verify the baseline:
   npm ci
   npm run typecheck
   npm test
   uv sync --frozen
   uv run --offline python -m unittest discover -s tests
   uv run --offline python conformance/m1/terminal.py
   uv run --offline a2h validate examples/happy-path.jsonl
   uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
4. Read the full issue with `gh issue view <ISSUE_NUMBER> --repo WangYuBo/a2h-protocol`, then list its acceptance criteria and non-goals.
5. Implement the issue following the repository conventions:
   - Write documentation in Chinese; use English for code and identifiers;
   - Use the standard-library unittest framework; do not add pytest;
   - Do not change a2h/0.1 or M1 protocol semantics or existing test expectations;
   - Update schemas, validator, docs, and tests together when changing wire format, disclosure rules, examples, or message types.
6. Re-run affected tests and baseline checks, then report changed files, implementation summary, evidence for each acceptance criterion, test results, and remaining questions.

Constraints:
- Do not git push or create a PR unless explicitly asked;
- Do not add a LICENSE without explicit permission;
- Stop and ask before making product decisions on ambiguous requirements.
```
