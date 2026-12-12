"""Creative analyst: grounded creative recommendations only when the request
asks for an edit/test/new creative. Visual claims are never fabricated:
without a configured vision model, recommendations cite copy text, segment
engagement data, and catalog metadata, and say so in the trace."""
from __future__ import annotations

import re

from code.agent.base import Component
from code.creative import creative_features as CF
from code.models.decisions import Finding


class CreativeAnalyst(Component):
    name = "creative_analyst"

    def run(self, ctx: dict) -> Finding:
        ctx["creative_recommendations"] = []
        ctx["creative_context"] = {}
        flags = ctx["brief"]["flags"]
        bundle = ctx["bundle"]
        question = bundle.request.get("question") or ""
        # 1) video-opening segment analysis
        if flags.get("mentions_video_segments") or "opening" in question.lower():
            rec = self._video_opening(ctx)
            if rec:
                ctx["creative_context"]["video_opening"] = rec["ctx"]
                ctx["creative_recommendations"].append(rec["rec"])
                return Finding(self.name, "video opening recommendation from segment engagement",
                               evidence_ids=[rec["rec"].get("source_id") or ""])
        # 2) peer-borrowed incentive (case_33 pattern)
        if flags.get("mentions_peer") and self._peer_rec(ctx):
            return Finding(self.name, "peer-borrowed creative test", data={})
        # 3) copy-sentence test (test-slot / shared-cap / asks to write a sentence)
        if flags.get("asks_test") or flags.get("test_slot") or flags.get("shared_cap") or flags.get("asks_creative_edit"):
            rec = self._copy_test(ctx, question)
            if rec:
                ctx["creative_recommendations"].append(rec)
                return Finding(self.name, "copy test recommendation", data={})
        # 4) new creative brief
        if flags.get("asks_new_creative"):
            rec = self._new_creative(ctx)
            if rec:
                ctx["creative_recommendations"].append(rec)
                return Finding(self.name, "new creative brief", data={})
        return Finding(self.name, "no creative recommendation triggered", data={})

    def _best_candidate(self, ctx):
        allocs = ctx.get("allocations") or []
        by_key = {(c.ad_variant_id, c.scope_id): c for c in ctx["candidates"]}
        if allocs:
            a = allocs[0]
            return by_key.get((a["ad_variant_id"], a["scope"]["scope_id"]))
        fundable = [c for c in ctx["candidates"] if c.fundable]
        return fundable[0] if fundable else (ctx["candidates"][0] if ctx["candidates"] else None)

    def _video_opening(self, ctx):
        repo = ctx["repo"]
        bundle = ctx["bundle"]
        asset_reg = ctx["asset_registry"]
        best = None
        for cand in ctx["candidates"]:
            dids = [d["delivery_id"] for d in cand.deliveries]
            feats = CF.features_for_ad(asset_reg, repo, cand.ad_variant_id, dids, bundle.as_of)
            segs = feats.get("segments") or []
            if len(segs) >= 2 and segs[0].get("cta_per_100") is not None:
                best = (cand, feats, segs)
                break
        if best is None:
            return None
        cand, feats, segs = best
        opening = segs[0]
        later = max(segs[1:], key=lambda s: (s["cta_per_100"] or 0.0))
        ctx["creative_context"]["segment_rates"] = segs
        subject_note = self._vision_subject(ctx, cand, later)
        if subject_note:
            opening_change = (f"Open with the {subject_note} at {later['reference']}, "
                              f"the moment that drew {later['cta_per_100']:.2f} CTA clicks per 100 playbacks, "
                              f"instead of the current opening ({opening['cta_per_100']:.2f} per 100).")
        else:
            opening_change = (
                f"Open with the moment at {later['reference']} that drew "
                f"{later['cta_per_100']:.2f} CTA clicks per 100 playbacks, "
                f"instead of the current opening ({opening['cta_per_100']:.2f} per 100)."
            )
        action = {
            "ad_variant_id": cand.ad_variant_id,
            "element": "video opening",
            "proposed_change": opening_change,
            "reference": later["reference"],
            "reason": (f"The later segment drew {later['cta_clicks']} CTA clicks from "
                       f"{later['playbacks_at_start']} starts, versus {opening['cta_clicks']} "
                       f"from {opening['playbacks_at_start']} in the opening segment."),
            "source_id": later["segment_report_id"],
        }
        return {"rec": action, "ctx": {"opening": opening, "later": later,
                                       "ad_variant_id": cand.ad_variant_id}}

    def _vision_subject(self, ctx, cand, later):
        """Describe the later-segment frame with a VL model when configured.

        Returns a short noun phrase for the opening-change sentence, or None
        (deterministic fallback; recorded in trace context)."""
        client = ctx.get("model_client")
        if client is None or not client.enabled or not client.cfg.vision_model:
            ctx["creative_context"]["vision"] = {"status": "unavailable"}
            return None
        from code.agent.model_client import downscale_b64
        from code.creative import video_inspector as VI
        from pathlib import Path
        import tempfile

        asset = ctx["asset_registry"].resolve(cand.ad_variant_id)
        if not asset.get("exists") or asset.get("ext") != ".mp4":
            ctx["creative_context"]["vision"] = {"status": "no_video_asset"}
            return None
        video_path = Path(ctx["asset_registry"].dataset_dir / asset["media_path"])
        with tempfile.TemporaryDirectory(prefix="meridian_frame_") as td:
            frame = Path(td) / "frame.jpg"
            if not VI.extract_frame(video_path, int(later["start_ms"]), frame):
                ctx["creative_context"]["vision"] = {"status": "frame_extract_failed"}
                return None
            img_b64 = downscale_b64(frame.read_bytes(), max_side=640)
        prompt = (
            "Look at this single ad-video frame and answer in JSON only. "
            "Field subject: write 3 to 8 words naming the main person, object or action actually visible in the frame. "
            "Field text_visible: transcribe any readable text exactly, or an empty string if none. "
            "Field cta_visible: name any visible call-to-action button or prompt, or an empty string if none. "
            "Describe only what is visible; never copy words from these instructions into the values."
        )
        out = client.generate_json(prompt, images_b64=[img_b64], vision=True, num_predict=120)
        subject = str((out or {}).get("subject") or "").strip()
        banned = ("short noun", "main on-screen", "main subject", "person, object")
        if not out or 3 > len(subject) or any(b in subject.lower() for b in banned):
            ctx["creative_context"]["vision"] = {"status": "model_failed"}
            return None
        ctx["creative_context"]["vision"] = {"status": "ok", "subject": str(out["subject"])[:120],
                                             "text_visible": str(out.get("text_visible") or "")[:160],
                                             "at_ms": later["start_ms"]}
        return str(out["subject"]).strip()

    def _peer_rec(self, ctx):
        repo = ctx["repo"]
        bundle = ctx["bundle"]
        peers = repo.peer_ads(bundle.campaign_id)
        if not peers:
            return False
        q_low = (bundle.request.get("question") or "").lower()
        named = [p for p in peers if (p.get("brand") or "").lower() in q_low]
        if named:
            peers = named
        cand = self._best_candidate(ctx)
        if cand is None:
            return False
        from code.creative import copy_analyzer

        peer = peers[0]
        incentives = copy_analyzer.incentive_phrases(peer.get("ad_copy") or "")
        ctx["creative_context"]["peer"] = {"ad_id": peer["ad_id"],
                                           "incentives": incentives,
                                           "copy": peer.get("ad_copy")}
        element = "delivery copy" if "free delivery" in incentives else "primary copy"
        _labels = {"off ": "discount", "free delivery": "free-delivery", "free shipping": "free-shipping",
                   "discount": "discount", "gift": "gift", "limited-time": "limited-time offer",
                   "limited time": "limited-time offer", "first-order": "first-order", "first order": "first-order"}
        inc_raw = incentives[0] if incentives else "the peer incentive"
        inc = _labels.get(inc_raw, inc_raw.strip())
        ctx["creative_recommendations"].append({
            "ad_variant_id": cand.ad_variant_id,
            "element": element,
            "proposed_change": f"Test a {inc} line that the client can actually offer, borrowed from the peer creative.",
            "reference": peer.get("ad_copy"),
            "source_id": peer["ad_id"],
        })
        return True

    def _copy_sentence(self, ctx, question):
        repo = ctx["repo"]
        q = question.lower()
        keywords = [w for w in re.findall(r"[a-z]{5,}", q)
                    if w in ("verification", "check", "test", "starter", "review", "expected", "output", "result")]
        # Base ad for a copy test: a funded ad whose copy does not already carry
        # the asked-for instruction (sample case_30 pattern).
        allocs = ctx.get("allocations") or []
        funded_ads = []
        by_key = {(c.ad_variant_id, c.scope_id): c for c in ctx["candidates"]}
        for a in allocs:
            c0 = by_key.get((a["ad_variant_id"], a["scope"]["scope_id"]))
            if c0 is not None and c0.ad_variant_id not in funded_ads:
                funded_ads.append(c0.ad_variant_id)
        cand = None
        for ad_id in funded_ads:
            row = repo.ad(ad_id) or {}
            copy_low = (row.get("ad_copy") or "").lower()
            if not any(k in copy_low for k in keywords if len(k) > 4):
                cand = by_key.get((ad_id, allocs[0]["scope"]["scope_id"])) if allocs else None
                if cand is None:
                    cand = next((c for c in ctx["candidates"] if c.ad_variant_id == ad_id), None)
                break
        if cand is None:
            cand = self._best_candidate(ctx)
        if cand is None:
            return None, None
        ad = repo.ad(cand.ad_variant_id) or {}
        from code.creative import copy_analyzer

        sents = copy_analyzer.sentences(ad.get("ad_copy") or "")
        if not sents:
            return cand, None
        scored = []
        for i, s in enumerate(sents):
            low = s.lower()
            score = sum(1 for k in keywords if k in low)
            scored.append((score, -i, s, i))
        scored.sort(reverse=True)
        return cand, scored[0] if scored else (0, 0, sents[0], 0)

    def _copy_test(self, ctx, question):
        cand, picked = self._copy_sentence(ctx, question)
        if cand is None:
            return None
        if picked is None:
            return {"ad_variant_id": cand.ad_variant_id, "element": "primary copy",
                    "proposed_change": "Test an explicit instruction-led version of the current copy."}
        _, _, sentence, idx = picked
        element = "second sentence of the copy" if idx == 1 else "primary copy"
        ctx["creative_context"]["copy_pick"] = {"sentence": sentence, "index": idx,
                                                "ad_variant_id": cand.ad_variant_id}
        proposed = self._model_copy_draft(ctx, cand, sentence, question)
        if proposed:
            ctx["creative_context"]["model_copy_draft"] = True
        else:
            proposed = f"Replace the sentence with an explicit version: make the instruction direct and specific (testing: {sentence})"
            ctx["creative_context"]["model_copy_draft"] = False
        return {
            "ad_variant_id": cand.ad_variant_id,
            "element": element,
            "reference": sentence,
            "proposed_change": proposed,
            "source_id": cand.ad_variant_id,
        }

    def _model_copy_draft(self, ctx, cand, sentence, question):
        client = ctx.get("model_client")
        if client is None or not client.enabled:
            return None
        repo = ctx["repo"]
        ad = repo.ad(cand.ad_variant_id) or {}
        prompt = (
            "You draft one replacement sentence for an ad copy test. "
            "Return JSON only: {\"proposed_change\": \"...\"}. "
            "The proposed_change must be a single concrete sentence (at most 30 words) "
            "that replaces the target sentence and states the instruction directly and explicitly. "
            "Keep every product claim truthful to the ad copy; do not invent offers, prices or features. "
            f"Ad copy: {ad.get('ad_copy') or ''}\n"
            f"Target sentence: {sentence}\n"
            f"Client ask (context): {question[:700]}\n"
            f"CTA label: {ad.get('cta') or ''}"
        )
        out = client.generate_json(prompt, num_predict=180)
        if not out:
            return None
        text = str(out.get("proposed_change") or "").strip()
        if 20 > len(text) or len(text) > 300 or "testing:" in text.lower():
            return None
        return text

    def _new_creative(self, ctx):
        cand = self._best_candidate(ctx)
        if cand is None:
            return None
        repo = ctx["repo"]
        ad = repo.ad(cand.ad_variant_id) or {}
        ctx["creative_context"]["new_creative_base"] = cand.ad_variant_id
        return {
            "ad_variant_id": None,
            "element": "new creative concept",
            "proposed_change": (f"Brief: open on the product in use, headline the outcome from the current ad "
                                f"({(ad.get('ad_copy') or '')[:80]}), and keep the CTA ({ad.get('cta') or 'current CTA'})."),
            "reference": ad.get("ad_copy"),
            "source_id": cand.ad_variant_id,
        }
