"""Upgraded Deterministic Expert Knowledge Retriever for EDA-PD-03 v1.

Zero third-party dependencies (Python 3.10+ stdlib only).
Implements the full `pd02-retrieval-api-v1` contract with backward-compatible bridges for:
  - `dsh/context-manager.mjs` (lines 84-88 compaction projection)
  - `macro_agent/knowledge.py` (`retrieve(folder, state, query, version)`)

Upgrades over EDA-PD-02 minimal baseline:
  1. Full 7-dimensional metadata hard filtering (pdk, stage, case_id/include_cross_case,
     macro_count, source_types, polarity, evaluation_level) + strict admission gate.
  2. Fail-closed backend_version interception with shadow-relevance diagnostics so
     version-incompatible backend queries never silently leak weak wildcard hits.
  3. Domain-curated bilingual lexicon (longest-match Chinese->English concept grouping +
     English EDA synonyms + stopword filtering).
  4. Field-weighted BM25 + IDF-weighted query concept coverage gate so out-of-scope
     queries (including near-domain adversarial queries) deterministically return `no_match`.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from kb_validator import KBValidationError, validate_entry

DEFAULT_LEXICON_PATH = Path(__file__).resolve().parents[1] / "data/bilingual_aliases.json"
DEFAULT_KB_PATH = Path(__file__).resolve().parents[1] / "data/knowledge_base_v1.json"

CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
ASCII_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[_.-][a-z0-9]+)*")
CJK_FUNC_CHARS = set("的了在和与中下上把被对从到为是之以于将或及很更都也并而但把向着过呢吗吧啊")


def load_lexicon(path: Path | None = None) -> dict[str, Any]:
    target = path or DEFAULT_LEXICON_PATH
    return json.loads(target.read_text(encoding="utf-8"))


class PD03Retriever:
    """Deterministic, auditable, version-qualified expert knowledge retriever."""

    def __init__(
        self,
        entries: list[dict[str, Any]],
        lexicon: dict[str, Any] | None = None,
        *,
        min_coverage: float = 0.28,
        bm25_k1: float = 1.5,
        bm25_b: float = 0.4,
    ) -> None:
        self.raw_entries = list(entries)
        self.lexicon = lexicon or load_lexicon()
        self.min_coverage = min_coverage
        self.bm25_k1 = bm25_k1
        self.bm25_b = bm25_b

        self.canonical_aliases: dict[str, list[str]] = self.lexicon.get("canonical_aliases", {})
        self.sorted_cn_terms = sorted(self.canonical_aliases.keys(), key=len, reverse=True)
        self.english_synonyms: dict[str, list[str]] = {
            k.lower(): [v.lower() for v in vals]
            for k, vals in self.lexicon.get("english_synonyms", {}).items()
        }
        self.stopwords: set[str] = {s.lower() for s in self.lexicon.get("stopwords", [])}

        # Partition admitted vs blocked entries at index time (re-checked deterministically)
        self._admitted_flags: list[bool] = []
        self._doc_indices: list[dict[str, float]] = []
        self._doc_lengths: list[float] = []
        df: Counter[str] = Counter()
        admitted_count = 0

        for entry in self.raw_entries:
            try:
                validate_entry(entry, require_active_admission=True, enforce_wildcard_scope=True)
                ok = True
                admitted_count += 1
            except KBValidationError:
                ok = False
            self._admitted_flags.append(ok)
            if ok:
                tf_map = self._index_entry(entry)
                self._doc_indices.append(tf_map)
                self._doc_lengths.append(sum(tf_map.values()))
                for term in tf_map:
                    df[term] += 1
            else:
                self._doc_indices.append({})
                self._doc_lengths.append(0.0)

        self.n_docs = max(admitted_count, 1)
        self.avgdl = (sum(self._doc_lengths) / self.n_docs) if self.n_docs else 1.0
        self.df = df
        self.idf_oov = math.log((self.n_docs + 0.5) / 0.5 + 1.0)

    def _idf(self, term: str) -> float:
        d = self.df.get(term, 0)
        if d == 0:
            return self.idf_oov
        return math.log((self.n_docs - d + 0.5) / (d + 0.5) + 1.0)

    def _tokenize_field_terms(self, text: str) -> list[str]:
        """Extract canonicalized terms from document text for inverted indexing."""
        if not text:
            return []
        lowered = text.lower()
        terms: list[str] = []

        # 1. Domain Chinese alias expansion (longest-match, also keep matched Chinese term)
        for cn in self.sorted_cn_terms:
            if cn in lowered:
                cnt = lowered.count(cn)
                for _ in range(cnt):
                    terms.append(cn)
                    terms.extend(self.canonical_aliases[cn])

        # 2. ASCII technical identifiers + subtokens + English synonyms
        for m in ASCII_TOKEN_RE.finditer(lowered):
            tok = m.group(0).strip("._-")
            if not tok or tok in self.stopwords:
                continue
            terms.append(tok)
            if tok in self.english_synonyms:
                terms.extend(self.english_synonyms[tok])
            # Also split snake_case / hyphenated / dotted identifiers into subtokens
            if "_" in tok or "-" in tok or "." in tok:
                norm_u = tok.replace("-", "_")
                if norm_u != tok:
                    terms.append(norm_u)
                for sub in re.split(r"[_.\-]+", tok):
                    if len(sub) >= 2 and sub not in self.stopwords:
                        terms.append(sub)
                        if sub in self.english_synonyms:
                            terms.extend(self.english_synonyms[sub])

        # 3. CJK spans -> 2-char bigrams & full runs (length 2..6) for lexical precision
        for m in CJK_RUN_RE.finditer(lowered):
            run = m.group(0)
            if 2 <= len(run) <= 6 and run not in self.stopwords:
                terms.append(run)
            for i in range(len(run) - 1):
                bg = run[i : i + 2]
                if bg not in self.stopwords and not (bg[0] in CJK_FUNC_CHARS and bg[1] in CJK_FUNC_CHARS):
                    terms.append(bg)

        return terms

    def _index_entry(self, entry: dict[str, Any]) -> dict[str, float]:
        """Build field-weighted term frequency map for one validated knowledge entry."""
        tf: dict[str, float] = {}

        def add_field(text: str, weight: float) -> None:
            for t in self._tokenize_field_terms(text):
                tf[t] = tf.get(t, 0.0) + weight

        app = entry["applicability"]
        content = entry["content"]
        src = entry["source"]

        # Field weights: high-signal identifiers/tags/aliases > title > summary/preconditions > body
        high_parts = [
            entry["entry_id"],
            " ".join(c for c in (app.get("case_ids") or []) if c != "*"),
            " ".join(content.get("related_rule_ids", [])),
            " ".join(entry.get("tags", [])),
            " ".join(entry.get("aliases", [])),
            " ".join(p for p in app["pdks"] if p != "pdk_agnostic"),
        ]
        add_field(" ".join(high_parts), 3.0)
        add_field(entry["title"], 2.5)
        add_field(content["summary"], 1.7)
        add_field(" ".join(entry.get("preconditions", [])), 1.4)
        add_field(content["recommendation"], 1.1)
        add_field(content["rationale"], 1.0)
        add_field(" ".join(content.get("limitations", [])), 0.9)
        add_field(f"{src['source_ref']} {src['section_or_page']} {src.get('citation') or ''}", 0.9)
        return tf

    def _extract_query_concepts(self, query: str) -> list[set[str]]:
        """Segment query into deduplicated bilingual semantic concept groups.

        Each concept group is a set of equivalent surface forms (e.g. {'宏占比', 'macro_area_ratio'}).
        Uncovered CJK phrases and OOV English tokens remain as independent concepts so out-of-scope
        queries cannot pass the IDF coverage gate via 1-2 generic overlapping words.
        """
        lowered = query.lower()
        concepts: list[set[str]] = []
        seen_signatures: set[frozenset[str]] = set()

        def add_concept(forms: set[str]) -> None:
            clean = {f.strip() for f in forms if f and f.strip()}
            if not clean:
                return
            sig = frozenset(clean)
            if sig not in seen_signatures:
                seen_signatures.add(sig)
                concepts.append(clean)

        # 1. Greedy longest-match CJK domain phrases -> canonical bilingual concept groups
        covered = [False] * len(lowered)
        for cn in self.sorted_cn_terms:
            start = 0
            while True:
                idx = lowered.find(cn, start)
                if idx == -1:
                    break
                end = idx + len(cn)
                if not any(covered[idx:end]):
                    for p in range(idx, end):
                        covered[p] = True
                    group = {cn} | set(self.canonical_aliases[cn])
                    # Also include subtokens of snake_case aliases for smooth matching
                    for al in list(group):
                        if "_" in al:
                            for sub in al.split("_"):
                                if len(sub) >= 3 and sub not in self.stopwords:
                                    group.add(sub)
                    add_concept(group)
                start = end

        # 2. ASCII technical identifiers (preserve underscore IDs; normalize dotted APIs & hyphenated prose)
        for m in ASCII_TOKEN_RE.finditer(lowered):
            tok = m.group(0).strip("._-")
            if not tok or tok in self.stopwords:
                continue
            # Single ascii letters (except meaningful ones like 'p', 'd') are noise
            if len(tok) == 1 and tok not in {"p", "d"}:
                continue
            # Preserve structured IDs (KB-*, MS-*, BLK-*) intact
            if re.match(r"^(kb|ms|blk)-", tok):
                add_concept({tok})
                continue
            # Dotted API symbols (e.g. pin_metrics.measure, context-manager.mjs): keep full + components
            if "." in tok and not re.fullmatch(r"\d+\.\d+[a-z]?", tok):
                parts = [p for p in tok.split(".") if len(p) >= 2 and p not in self.stopwords]
                group = {tok} | set(parts)
                for p in parts:
                    if "-" in p:
                        group.add(p.replace("-", "_"))
                    if p in self.english_synonyms:
                        group.update(self.english_synonyms[p])
                add_concept(group)
                continue
            # Hyphenated English prose (e.g. integer-dbu, pin-based, mixed-size) -> split into word concepts
            if "-" in tok and not re.search(r"-v\d", tok):
                norm_u = tok.replace("-", "_")
                sub_parts = [p for p in tok.split("-") if len(p) >= 2 and p not in self.stopwords]
                if len(sub_parts) >= 2:
                    for sp in sub_parts:
                        g = {sp, norm_u}
                        if sp in self.english_synonyms:
                            g.update(self.english_synonyms[sp])
                        add_concept(g)
                else:
                    g = {tok, norm_u} | set(sub_parts)
                    for sp in sub_parts:
                        if sp in self.english_synonyms:
                            g.update(self.english_synonyms[sp])
                    add_concept(g)
                continue
            group = {tok}
            if tok in self.english_synonyms:
                group.update(self.english_synonyms[tok])
            add_concept(group)

        # 3. Remaining uncovered CJK spans -> filter stopwords/function chars, emit clean bigrams
        idx = 0
        n = len(lowered)
        while idx < n:
            if not covered[idx] and "\u4e00" <= lowered[idx] <= "\u9fff":
                j = idx
                while j < n and not covered[j] and "\u4e00" <= lowered[j] <= "\u9fff":
                    j += 1
                span = lowered[idx:j]
                # Remove stopwords inside span cleanly
                sub_spans = [span]
                for sw in sorted(self.stopwords, key=len, reverse=True):
                    if "\u4e00" <= sw[0] <= "\u9fff" and len(sw) >= 2:
                        next_subs = []
                        for s in sub_spans:
                            next_subs.extend(part for part in s.split(sw) if part)
                        sub_spans = next_subs
                for part in sub_spans:
                    # Trim leading/trailing functional characters
                    trimmed = part
                    while trimmed and trimmed[0] in CJK_FUNC_CHARS:
                        trimmed = trimmed[1:]
                    while trimmed and trimmed[-1] in CJK_FUNC_CHARS:
                        trimmed = trimmed[:-1]
                    if len(trimmed) < 2:
                        continue
                    # Split around internal functional chars like 的/与/和/在
                    chunks = re.split("[" + "".join(CJK_FUNC_CHARS) + "]+", trimmed)
                    for ch in chunks:
                        if len(ch) < 2 or ch in self.stopwords:
                            continue
                        if len(ch) <= 3:
                            forms = {ch}
                            if len(ch) == 3:
                                forms.add(ch[:2])
                                forms.add(ch[1:])
                            add_concept(forms)
                        else:
                            # Non-overlapping 2-char stride + tail bigram prevents excessive dilution
                            for pos in range(0, len(ch) - 1, 2):
                                bg = ch[pos : pos + 2]
                                if bg not in self.stopwords:
                                    add_concept({bg})
                            if len(ch) % 2 == 1:
                                tail = ch[-2:]
                                if tail not in self.stopwords:
                                    add_concept({tail})
                idx = j
            else:
                idx += 1

        return concepts

    def _score_doc(
        self,
        doc_idx: int,
        concepts: list[set[str]],
        query_lower: str,
        case_filter: str | None,
    ) -> tuple[float, float, list[str], int]:
        """Compute hybrid (IDF coverage + field-weighted BM25 + exact anchor boost)."""
        tf_map = self._doc_indices[doc_idx]
        dl = self._doc_lengths[doc_idx]
        entry = self.raw_entries[doc_idx]

        if not concepts or not tf_map:
            return 0.0, 0.0, [], 0

        total_idf = 0.0
        matched_idf = 0.0
        bm25_sum = 0.0
        matched_terms: list[str] = []
        matched_concepts = 0

        for group in concepts:
            # Determine concept IDF: prefer known KB terms inside group if any exist; else OOV IDF
            in_vocab = [t for t in group if self.df.get(t, 0) > 0]
            if in_vocab:
                # Use highest-IDF in-vocab canonical form as concept specificity
                concept_idf = max(self._idf(t) for t in in_vocab)
            else:
                concept_idf = self.idf_oov

            total_idf += concept_idf

            # Check if doc contains any surface form in this concept group
            hit_forms = [t for t in group if t in tf_map]
            if hit_forms:
                matched_concepts += 1
                best_tf = max(tf_map[t] for t in hit_forms)
                best_form = max(hit_forms, key=lambda t: (tf_map[t], self._idf(t)))
                matched_terms.append(best_form)
                matched_idf += concept_idf
                denom = best_tf + self.bm25_k1 * (1.0 - self.bm25_b + self.bm25_b * dl / self.avgdl)
                bm25_sum += concept_idf * (best_tf * (self.bm25_k1 + 1.0)) / denom

        if matched_concepts == 0 or total_idf <= 0.0:
            return 0.0, 0.0, [], 0

        idf_coverage = matched_idf / total_idf
        bm25_norm = bm25_sum / (bm25_sum + 4.5)

        # Gentle deterministic exact-anchor boost (exact entry_id / MS-* rule / specific case_id)
        exact_boost = 0.0
        if entry["entry_id"].lower() in query_lower:
            exact_boost += 0.25
        for rid in entry["content"].get("related_rule_ids", []):
            if rid.lower() in query_lower:
                exact_boost += 0.15
                break
        entry_cases = entry["applicability"].get("case_ids") or ["*"]
        if case_filter and case_filter in entry_cases and "*" not in entry_cases:
            exact_boost += 0.06

        # Gate: avoid random 1-generic-word matches on multi-concept OOV queries
        score = round(min(1.0, 0.62 * idf_coverage + 0.38 * bm25_norm + exact_boost), 4)
        return score, round(idf_coverage, 4), sorted(set(matched_terms)), matched_concepts

    def retrieve(self, request: dict[str, Any]) -> dict[str, Any]:
        """Execute pd02-retrieval-request-v1 and return pd02-retrieval-response-v1."""
        if not isinstance(request, dict) or request.get("schema_version") != "pd02-retrieval-request-v1":
            raise KBValidationError("invalid retrieval request schema_version")

        query = request.get("query", "")
        bv = request.get("backend_version", "")
        state_id = request.get("state_id", "")
        if (
            not isinstance(query, str)
            or not query.strip()
            or len(query) > 1200
            or not isinstance(bv, str)
            or not bv.strip()
            or not isinstance(state_id, str)
            or len(state_id.strip()) < 6
        ):
            return {
                "schema_version": "pd02-retrieval-response-v1",
                "query": str(query),
                "status": "invalid_query",
                "no_match_reason": "query (1..1200 chars), backend_version, and state_id (>=6 chars) are required",
                "authority": "reference_data_only",
                "backend_version": str(bv),
                "state_id": str(state_id),
                "hits": [],
                "total_matches": 0,
                "truncated": False,
                "excluded": [],
                "evidence_ref": None,
            }

        flt = request.get("filters") or {}
        top_k = max(1, min(10, int(request.get("top_k", 3))))
        min_score = float(request.get("min_score", 0.25))
        eff_min_cov = min(self.min_coverage, min_score)

        concepts = self._extract_query_concepts(query)
        query_lower = query.lower()

        pdk = flt.get("pdk")
        stage = flt.get("stage")
        case_id = flt.get("case_id")
        include_cross = flt.get("include_cross_case", True)
        macro_count = flt.get("macro_count")
        source_types = set(flt.get("source_types") or [])
        polarity = flt.get("polarity")
        eval_level = flt.get("evaluation_level")

        hits: list[dict[str, Any]] = []
        excluded: list[dict[str, str]] = []
        version_blocked_count = 0
        relevant_version_blocked_count = 0
        max_blocked_shadow_score = 0.0
        scope_eligible_count = 0

        for idx, entry in enumerate(self.raw_entries):
            eid = entry.get("entry_id", "UNKNOWN")
            sref = entry.get("source", {}).get("source_ref", "unknown")

            # 1. Admission gate
            if not self._admitted_flags[idx]:
                excluded.append({"entry_id": eid, "source_ref": sref, "reason": "unverified_entry_blocked"})
                continue

            app = entry["applicability"]

            # 2. 7-dimensional metadata hard filters
            if pdk and pdk not in app["pdks"] and "pdk_agnostic" not in app["pdks"]:
                excluded.append({"entry_id": eid, "source_ref": sref, "reason": "pdk_mismatch"})
                continue
            if stage and stage not in app["stages"]:
                excluded.append({"entry_id": eid, "source_ref": sref, "reason": "stage_mismatch"})
                continue

            entry_cases = app.get("case_ids") or ["*"]
            if case_id:
                if include_cross:
                    if case_id not in entry_cases and "*" not in entry_cases:
                        excluded.append({"entry_id": eid, "source_ref": sref, "reason": "case_scope_mismatch"})
                        continue
                else:
                    if case_id not in entry_cases:
                        excluded.append({"entry_id": eid, "source_ref": sref, "reason": "case_scope_mismatch"})
                        continue

            if macro_count is not None:
                lo, hi = app["macro_scale"]["min_macros"], app["macro_scale"]["max_macros"]
                if macro_count < lo or (hi is not None and macro_count > hi):
                    excluded.append({"entry_id": eid, "source_ref": sref, "reason": "macro_scale_out_of_range"})
                    continue

            if source_types and entry["source_type"] not in source_types:
                excluded.append({"entry_id": eid, "source_ref": sref, "reason": "case_scope_mismatch"})
                continue
            if polarity and entry["polarity"] != polarity:
                excluded.append({"entry_id": eid, "source_ref": sref, "reason": "case_scope_mismatch"})
                continue
            if eval_level and eval_level not in app["evaluation_levels"]:
                excluded.append({"entry_id": eid, "source_ref": sref, "reason": "case_scope_mismatch"})
                continue

            # 3. Backend version compatibility hard gate (with shadow-relevance diagnostic)
            if bv not in app["backend_versions"] and "*" not in app["backend_versions"]:
                version_blocked_count += 1
                excluded.append({"entry_id": eid, "source_ref": sref, "reason": "document_backend_incompatible"})
                sh_score, sh_cov, _, sh_mc = self._score_doc(idx, concepts, query_lower, case_id)
                if sh_score >= min_score and sh_cov >= eff_min_cov and (len(concepts) < 3 or sh_mc >= 2 or sh_cov >= 0.45):
                    relevant_version_blocked_count += 1
                    if sh_score > max_blocked_shadow_score:
                        max_blocked_shadow_score = sh_score
                continue

            scope_eligible_count += 1

            # 4. Hybrid BM25 + IDF query-coverage scoring
            score, cov, matched_terms, matched_concepts = self._score_doc(idx, concepts, query_lower, case_id)
            min_concept_ok = (len(concepts) < 3) or (matched_concepts >= 2) or (cov >= 0.45)
            if score < min_score or cov < eff_min_cov or not min_concept_ok:
                excluded.append({"entry_id": eid, "source_ref": sref, "reason": "below_score_threshold"})
                continue

            full_text = f"{entry['content']['summary']} 建议：{entry['content']['recommendation']}"
            hits.append({
                "chunk_id": f"{eid}:{entry['source']['content_version'][:12]}",
                "entry_id": eid,
                "title": entry["title"],
                "source_ref": sref,
                "section_or_page": entry["source"]["section_or_page"],
                "content_version": entry["source"]["content_version"],
                "backend_version": bv,
                "applicable_backend_versions": app["backend_versions"],
                "reviewed_at": entry["verification"]["reviewed_at"],
                "source_type": entry["source_type"],
                "polarity": entry["polarity"],
                "verification_status": entry["verification"]["status"],
                "matched_terms": matched_terms,
                "score": score,
                "text": full_text,
                "related_rule_ids": entry["content"].get("related_rule_ids", []),
            })

        hits.sort(key=lambda h: (-h["score"], h["entry_id"]))

        # Fail-closed version interception:
        # If version-blocked backend-specific entries clearly dominate any generic '*' fallback hits
        # (no explicit-version compatible hit matched, and blocked shadow score strictly beats best '*' hit),
        # refuse with `incompatible_version` and empty hits instead of leaking weak generic literature.
        has_explicit_version_hit = any("*" not in h["applicable_backend_versions"] for h in hits)
        best_hit_score = hits[0]["score"] if hits else 0.0
        if (
            relevant_version_blocked_count > 0
            and not has_explicit_version_hit
            and (not hits or max_blocked_shadow_score > best_hit_score + 0.12)
        ):
            hits = []
            status = "incompatible_version"
            reason = (
                f"Blocked {relevant_version_blocked_count} query-relevant entries incompatible with "
                f"backend_version='{bv}' (fail-closed; no explicit-version match available)"
            )
        elif hits:
            status = "matched"
            reason = None
        elif scope_eligible_count == 0 and version_blocked_count > 0:
            status = "incompatible_version"
            reason = f"All {version_blocked_count} scope-matching entries are incompatible with backend_version='{bv}'"
        else:
            status = "no_match"
            reason = "No verified knowledge entry met metadata filters, coverage gate, and score threshold"

        total = len(hits)
        resp: dict[str, Any] = {
            "schema_version": "pd02-retrieval-response-v1",
            "query": query,
            "status": status,
            "no_match_reason": reason,
            "authority": "reference_data_only",
            "backend_version": bv,
            "state_id": state_id,
            "hits": hits[:top_k],
            "total_matches": total,
            "truncated": total > top_k,
            "excluded": excluded,
            "evidence_ref": None,
        }
        resp_hash = hashlib.sha256(
            json.dumps(resp, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:16]
        resp["evidence_ref"] = f"retrieval/{resp_hash}.json"
        return resp


def project_for_context_manager(response: dict[str, Any]) -> dict[str, Any]:
    """Exact projection consumed by dsh/context-manager.mjs lines 84-88."""
    return {
        "query": response["query"],
        "status": response["status"],
        "evidence_ref": response["evidence_ref"],
        "hits": [
            {
                "chunk_id": h["chunk_id"],
                "source_ref": h["source_ref"],
                "section_or_page": h["section_or_page"],
                "excerpt": h["text"][:240],
            }
            for h in response["hits"]
        ],
    }


def retrieve_legacy_compatible(
    retriever: PD03Retriever,
    folder: str | Path,
    state: dict[str, Any],
    query: str,
    version: str | None = None,
    *,
    stage: str | None = None,
    pdk: str | None = None,
    macro_count: int | None = None,
) -> dict[str, Any]:
    """Drop-in compatible adapter matching macro_agent/knowledge.py retrieve(folder, state, query, version).

    Preserves exact state['contract']['backend_version'] check, persists JSON receipt to
    `<folder>/retrieval/<sha16>.json`, and returns a pd02-retrieval-response-v1 payload.
    """
    contract = state.get("contract", {})
    backend_version = str(contract.get("backend_version", ""))
    case_id = contract.get("case_id")
    state_id = str(state.get("state_id") or hashlib.sha256(
        json.dumps(state, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:24])

    if version and version != backend_version:
        return {
            "schema_version": "pd02-retrieval-response-v1",
            "query": query,
            "status": "incompatible_version",
            "no_match_reason": f"Requested version '{version}' != contract backend_version '{backend_version}'",
            "authority": "reference_data_only",
            "backend_version": backend_version,
            "state_id": state_id,
            "hits": [],
            "total_matches": 0,
            "truncated": False,
            "excluded": [],
            "evidence_ref": None,
        }

    req = {
        "schema_version": "pd02-retrieval-request-v1",
        "query": query,
        "backend_version": backend_version,
        "state_id": state_id,
        "filters": {
            "pdk": pdk or contract.get("pdk"),
            "stage": stage,
            "case_id": case_id,
            "macro_count": macro_count,
            "include_cross_case": True,
        },
        "top_k": 3,
        "min_score": 0.25,
    }
    resp = retriever.retrieve(req)

    # Persist durable receipt matching macro_agent/knowledge.py lines 37-39
    out_dir = Path(folder) / "retrieval"
    out_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(
        json.dumps(resp, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]
    target = out_dir / f"{digest}.json"
    target.write_text(json.dumps(resp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    resp["evidence_ref"] = str(target)
    return resp
