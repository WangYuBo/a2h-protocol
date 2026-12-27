# A2H · Agent-to-Hiring Protocol

[中文](README.md) | [English](README.en.md) | [Français](README.fr.md) | [Deutsch](README.de.md) | [日本語](README.ja.md)

> Permettre aux entreprises et aux candidats de trouver directement et rapidement une relation de travail qui leur convienne mutuellement. Chaque partie choisit elle-même ses critères de sélection et la portée de ses divulgations, tout en conservant des données portables et le droit de se retirer. Le protocole ne dépend d'aucune plateforme de recrutement unique et n'exige ni achat de visibilité, ni déverrouillage de coordonnées, ni commission de mise en relation.

## Essayer d'abord une connexion directe entre les deux parties

[**Guide opérationnel M1**](docs/m1.md) · [Décisions du protocole](docs/decisions/m1.md) · [Validation conjointe](docs/reviews/m1.md)

Utilisez Node.js 24 et exécutez les commandes suivantes à la racine du dépôt. Aucun compte, service en ligne ou clé de modèle n'est nécessaire.

```sh
npm run demo
npm run candidate -- --help
npm run recruiter -- --help
```

Deux points de terminaison TypeScript indépendants vérifient d'abord les exigences de présence sur site, puis le recruteur formule la première proposition. Le candidat évalue localement si le budget lui convient et décide lui-même de divulguer ou non sa fourchette de rémunération souhaitée. La démonstration utilise des données fictives et des approbations simulées. La CLI d'approbation indépendante nécessite une confirmation interactive. Python fournit par ailleurs une vérification de signature en lecture seule.

M1 utilise un format expérimental distinct `a2h/0.2-m1`, qui couvre la vérification bidirectionnelle des salaires ; il ne s'agit pas d'une publication v0.2 complète. Les fichiers sont signés mais non chiffrés et **réservés aux données fictives**. La suite décrit la v0.1 existante.

**Statut : brouillon expérimental v0.1 · protocole de coordination pré-engagement (pre-commitment).** La v0.1 s'arrête à la « présentation mutuelle » ; les actions à fort engagement (entretiens, évaluations, offres, etc.) sont renvoyées à une couche d'engagement ultérieure. Le dépôt actuel contient la spécification du protocole, les JSON Schema, un validateur de référence ainsi que des sessions d'exemple complètes et minimales ; il ne définit pas encore les liaisons de transport, les signatures d'identité ni les algorithmes de correspondance. Le code est hébergé sur [GitHub](https://github.com/WangYuBo/a2h-protocol). Les conclusions et modifications issues de la revue « 元反空 » (méta, contre, vide) figurent dans [`docs/meta-review.md`](docs/meta-review.md).

## Pourquoi ce protocole est nécessaire

Les deux parties du recrutement disposent déjà (ou disposeront bientôt) de leurs propres agents, bases de données et bases de connaissances. Le vrai problème n'est pas « peut-on envoyer un message ? », mais plutôt les points suivants :

- **Les CV et les détails des postes ne doivent pas être échangés en bloc pour faciliter la correspondance.** La correspondance peut s'effectuer localement de chaque côté ; seules les conclusions et éléments de preuve strictement nécessaires sont échangés.
- **La « communication libre » contournerait la décision humaine.** Ce qui peut être communiqué et le moment où les coordonnées sont échangées doivent être encadrés par des autorisations explicites et des divulgations révocables.
- **Une conversation ne vaut pas engagement.** Un « tu peux m'envoyer un e-mail » dans un chat ne doit pas être interprété par un agent comme une autorisation ; les actions critiques doivent laisser une trace de consentement auditable.
- **Les deux parties ne se font pas naturellement confiance.** Il faut une séquence de messages rejouable, des réessais idempotents, des périmètres d'autorisation au niveau des champs et des dates d'expiration, plutôt qu'une simple carte en texte libre.

A2H conçoit le protocole au niveau applicatif : il n'impose ni modèle, ni base de données, ni base vectorielle, ni format de CV ; il définit uniquement **qui peut dire quoi, divulguer quoi et faire quoi, dans quelles conditions**.

## Architecture

```text
        招聘方（本地数据域）                         求职方（本地数据域）
 ┌──────────────────────────────┐          ┌──────────────────────────────┐
 │ 招聘数据库 · 岗位/团队知识库  │          │ 简历数据库 · 经历/偏好知识库  │
 │            ▼                 │          │            ▼                 │
 │     招聘方 Agent             │          │       求职方 Agent           │
 │  匹配 · 策略 · 人工审批       │          │  匹配 · 策略 · 人工审批       │
 └──────────────┬───────────────┘          └──────────────┬───────────────┘
                │            A2H 消息（传输无关）          │
                └──────────────────► ◄───────────────────┘
                    发现 → 匹配提议 → 协商 → 受控披露
                    → 沟通 → 双方人工同意后介绍 → 关闭
```

Les bases de données et les bases de connaissances restent toujours de chaque côté. Seule une **Intent (carte d'intention)** à gros grain est publiquement visible ; les données au niveau des champs circulent par étapes via `disclosure.request → disclosure.respond → evidence.share`. Divulgation et présentation se déclenchent à la demande : une fois la correspondance acceptée, le dialogue direct est possible sans échanger auparavant le moindre champ de CV.

## Position de la v0.1 sur l'échelle d'engagement

| Niveau | Support protocolaire | Seuil humain (v0.1) |
|---|---|---|
| Intérêt | Intent (couche de découverte, hors protocole) | Vérification locale des PII par la politique |
| Correspondance | `match.propose` / `match.respond` | Automatique possible |
| Divulgation | `disclosure.*` / `evidence.share` | `identity.*` et `compensation.*` doivent être `human` ; `contact.*` interdit |
| Présentation | `introduce.*` / `contact.share` | `human` des deux côtés |
| Engagement | Entretiens, évaluations, offres… | Non défini, renvoyé à la couche d'engagement ultérieure |

## Décisions de conception clés

| Décision | Signification |
|---|---|
| Les données ne quittent pas leur domaine | Les messages du protocole ne transportent ni CV complet, ni base de postes, ni index ; uniquement des conclusions, des déclarations structurées et des références à des sources locales. |
| Correspondance d'abord, divulgation ensuite | La session de négociation ne s'ouvre qu'après `match.respond=accept` ; toute divulgation doit être autorisée champ par champ, pour un usage précis et pour une durée limitée, et il reste possible de ne rien divulguer. |
| Deux niveaux d'autorisation | `policy` (autorisation automatique par une politique permanente) et `human` (accusé d'approbation humaine). Les autorisations `identity.*` et `compensation.*` doivent être `human`. |
| Passerelle dédiée pour les coordonnées | `contact.*` ne peut être obtenu ni via une demande de divulgation générique ni via une autorisation générique ; il passe uniquement par `introduce.propose → introduce.respond → contact.share`, et la présentation exige un accord `human` des deux parties. |
| Une conversation n'est pas une autorisation | `dialogue.message` ne modifie jamais une autorisation ni l'état de la session ; tout changement d'état passe par un message explicite. |
| Le silence vaut refus | Les propositions, demandes de divulgation et propositions de présentation deviennent caduques à l'expiration et ne peuvent pas être validées après coup ; passé ce délai, seuls la clôture de la session ou une nouvelle proposition sont possibles. |
| Révocable | Une autorisation de divulgation peut être révoquée à tout moment via `disclosure.revoke` ; aucune divulgation n'est possible après la clôture de la session. |
| Une déclaration n'est pas un fait | Chaque preuve indique sa source et son niveau de preuve ; le protocole lui-même ne « vérifie » aucun contenu de CV. |
| Rejouable | Le validateur de référence rejoue les messages dans l'ordre causal et vérifie la machine à états, les références aux accusés de réception, le périmètre des autorisations et les dates d'expiration. |

## Démarrage rapide

Prérequis : Python 3.12+ et [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run a2h demo
uv run a2h validate examples/happy-path.jsonl
uv run a2h validate examples/minimal-path.jsonl
uv run --offline python -m unittest discover -s tests -v
```

`a2h demo --jsonl` produit le JSON Lines de la session d'exemple intégrée, à partir duquel `examples/happy-path.jsonl` est généré. `examples/minimal-path.jsonl` présente le chemin minimal sans aucune divulgation ni présentation (correspondance → dialogue → clôture). `a2h validate <file.jsonl> --json` produit un résumé de session lisible par machine. Codes de sortie : `0` succès, `1` erreur de protocole ou de format de message, `2` erreur de fichier ou d'utilisation.

## Faire installer le dépôt par un agent et traiter une issue

Confiez les modèles de prompt des sections 7 et 8 de [`AGENTS.fr.md`](AGENTS.fr.md) à un agent de programmation tel que Claude Code ou Codex, en remplaçant `<ISSUE_NUMBER>` et `<BRANCH>` ; l'agent peut alors cloner le dépôt, installer les dépendances, effectuer la validation de référence, puis modifier le code, ajouter des tests et rendre compte du résultat selon l'issue GitHub indiquée.

## Structure du dépôt

| Chemin | Contenu |
|---|---|
| [`AGENTS.fr.md`](AGENTS.fr.md) | Point d'entrée générique pour les agents : installation, documents obligatoires, validation de référence, conventions de modification et modèles de prompt prêts à copier. Les versions anglaise, française, allemande et japonaise sont accessibles via le sélecteur de langue en tête de document. |
| [`docs/protocol.md`](docs/protocol.md) | Texte normatif v0.1 : objets, messages, machine à états, autorisations, exigences de sécurité. Traduction de référence en anglais : [`docs/protocol.en.md`](docs/protocol.en.md). |
| [`docs/architecture.md`](docs/architecture.md) | Architecture, modes de déploiement (direct/relais/portable) et déroulé chronologique d'une session complète. |
| [`docs/meta-review.md`](docs/meta-review.md) | Recadrage de positionnement, correctifs de failles et limites issus de la revue « 元反空 » (méta, contre, vide). |
| [`docs/threat-model.md`](docs/threat-model.md) | Modèle de menaces : ce que la v0.1 traite déjà et ce qui reste au stade de feuille de route. |
| [`docs/roadmap.md`](docs/roadmap.md) | Feuille de route complète : éléments terminés, prochaines tâches d'ingénierie et questions ouvertes à trancher. |
| [`docs/policy-and-approval.md`](docs/policy-and-approval.md) | API et limites du vérificateur de politique de divulgation préalable à l'envoi et du module de référence des accusés d'approbation locale. |
| [`docs/transport-simulator.md`](docs/transport-simulator.md) | API, sémantique et limites du simulateur de liaison de transport en mémoire/HTTP (il ne s'agit pas d'une liaison de transport de production). |
| [`docs/research/2026-12-agent-protocols.md`](docs/research/2026-12-agent-protocols.md) | Étude de décembre 2026 sur les protocoles inter-agents : choix parmi A2A/MCP/AP2/UCP et recommandations pour A2H (y compris les artefacts bruts du workflow). |
| [`schemas/`](schemas/) | JSON Schema 2020-12 : `envelope`, `intent` et 11 types de payload. |
| [`src/a2h/`](src/a2h/) | Implémentation de référence : validation de Schema, validateur de rejeu de session, CLI, génération d'exemples, vérificateur de politique, accusés d'approbation et simulateur de transport. |
| [`examples/`](examples/) | Cartes d'intention fictives et exemples complet, minimal, refus de correspondance, refus de divulgation, révocation, expiration et multi-session. |
| [`conformance/`](conformance/) | Cas de test de référence inter-implémentations pour M1, et vecteurs de test structurels et sémantiques lisibles par machine pour la v0.1 ([`v01/vectors.json`](conformance/v01/vectors.json)). |
| [`tests/`](tests/) | Tests unitaires, rejeu des vecteurs de test, fuzzing déterministe, ainsi que tests de politique, d'approbation et de transport. |

## Périmètre de la v0.1

**Défini** : carte d'intention ; 11 types de messages (proposition/réponse de correspondance, demande/autorisation/refus/révocation de divulgation, partage de preuve, dialogue, proposition/réponse de présentation, partage de coordonnées, clôture de session) ; machine à états de session à quatre états (`proposed → negotiating → introduced → closed`) ; sélecteurs de champs et périmètres d'autorisation ; `contact.*` interdit dans la divulgation générique, `identity.*`/`compensation.*` soumis à autorisation humaine ; validateur de référence. La v0.1 est un protocole **pré-engagement** : l'état final peut être `closed`, ou `introduced` pour être remis à un échange hors ligne ou à une couche d'engagement ultérieure.

**Non défini** : les actions de la **couche d'engagement** (entretiens, évaluations, offres, etc., à concevoir séparément ultérieurement) ; le registre et la découverte d'agents, la couche de transport et le chiffrement de bout en bout, les signatures et l'authentification d'identité, l'interface et la vérification des justificatifs pour les approbations humaines, les algorithmes de classement des correspondances, les agents multi-niveaux (chasseurs de têtes/sous-traitance), le traitement des litiges et les processus de conformité. Ces sujets sont volontairement renvoyés aux versions ultérieures ou aux liaisons de transport, voir [`docs/roadmap.md`](docs/roadmap.md).

## Feuille de route

La feuille de route complète et les questions ouvertes figurent dans [`docs/roadmap.md`](docs/roadmap.md).

- **Terminé (M1)** : vérification hors ligne des conditions de travail en connexion directe entre les deux parties, voir [Guide opérationnel M1](docs/m1.md).
- **Terminé (ingénierie v0.1)** : vecteurs de test JSON Schema et fuzzing déterministe ; exemples complets multi-scénarios (refus de correspondance, refus de divulgation, révocation, expiration, multi-session) ; objets d'erreur lisibles par machine ; simulateur de liaison de transport ; vérificateur de politique préalable à l'envoi et module de référence des accusés d'approbation ; spécification en anglais ([`docs/protocol.en.md`](docs/protocol.en.md)).
- **Priorités v0.2** : autorisation vérifiable et divulgation contrôlée — accusés de réception vérifiables via `authorization.ref`, liaison de transport et intégrité des messages, annuaire d'identités et de clés, contrôle de divulgation avant envoi ; entretiens, évaluations et offres reportés.
- **Questions de recherche ultérieures** : couche d'engagement (entretiens/évaluations/offres), preuves de suppression et de retrait, chaînes de délégation multi-parties, équité de la correspondance et protection des métadonnées.

Les points suivants attendent encore une décision du propriétaire du projet : première liaison de transport et langage d'implémentation, priorité ou non à l'alignement avec l'écosystème existant des protocoles d'agents, juridiction de déploiement cible et base de conformité, périmètre d'évolution de l'implémentation de référence.

## Quand ne pas utiliser A2H

| Scénario | Système plus adapté | Raison |
|---|---|---|
| Parties en confiance (mobilité interne, collaboration entre connaissances) | Communication directe + contrat/confirmation par e-mail | Le coût de structuration du protocole dépasse le bénéfice |
| Recrutement à faible valeur, à fort volume et en masse | Plateforme de recrutement / filtrage ATS | Coût trop élevé de la négociation bidirectionnelle et des approbations humaines |
| Aucune des deux parties ne souhaite divulguer le moindre champ | Mise en relation neutre et fiable, intersection d'ensembles respectueuse de la vie privée (PSI) / calcul multipartite sécurisé | A2H ne fournit pas de correspondance à divulgation nulle |
| Audit réglementaire et preuve de non-discrimination au cœur du besoin | Système de recrutement conforme + audit indépendant | A2H ne vérifie pas l'équité et ne remplace pas les procédures légales |
| Simple collecte ponctuelle de formulaires | Formulaire de candidature structuré | Ni machine à états de session ni chaîne d'autorisation ne sont nécessaires |

A2H n'exige pas non plus que les deux parties disposent d'un agent en ligne permanent : le transcript est un document JSON Lines portable, qui peut être transmis par e-mail, via un ATS ou par téléversement manuel, puis vérifié indépendamment par l'une ou l'autre partie avec `a2h validate`. Voir [`docs/architecture.md`](docs/architecture.md) pour plus de détails.

## Licence

Copyright 2026 WangYuBo. Ce projet est distribué sous [Apache License 2.0](LICENSE), voir [NOTICE](NOTICE) pour plus de détails.
