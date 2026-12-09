from collections import defaultdict
import json
import hashlib
from .config import DATA
from .ci import SLOTS, FIELDS

from .ranking import Ranker, expand


class Library:
    def __init__(self):
        raw = (DATA / "tree.json").read_bytes()
        graph = json.loads((DATA / "roles.json").read_bytes())
        if hashlib.sha256(raw).hexdigest() != graph["source"]["sha256"]:
            raise ValueError("角色图与法规树版本不匹配")
        tree = json.loads(raw)
        self.roles = {r["id"]: r["label"] for r in graph["roles"]}
        self.vocab = {r["id"]: [r["label"], r["recognition"]] for r in graph["roles"]}
        self.nodes = {n["id"]: n for n in tree["nodes"]}
        self.units = {i:n for i,n in self.nodes.items() if n["kind"] == "norm_unit"}
        self.refs = tree["curated_references"]
        self.external = {r["source_node_id"] for r in tree["external_reference_list"]}
        self.siblings = defaultdict(list)
        bindings = defaultdict(lambda:defaultdict(set))
        for b in graph["tree_bindings"]:
            for slot,value in b["slots"].items():
                bindings[b["unit_id"]][slot].update(value["role_ids"])
        self.ranker=Ranker(self.units,bindings)
        self.descendants=defaultdict(list)
        law = (DATA / "law.txt").read_text(encoding="utf-8-sig")
        for i,n in self.units.items():
            a = n["attributes"]
            q = a["source_quote"]
            span = a["source_file_span"]
            if law[span["start"]:span["end"]] != q:
                raise ValueError("法条引文定位失败 "+i)
            self.siblings[n["parent"]].append(i)
            ancestor=n["parent"]
            while ancestor:
                self.descendants[ancestor].append(i)
                ancestor=self.nodes[ancestor]["parent"]

    def search(self,query,limit=7):
        return self.ranker.rank(query,limit)

    def provision(self,i):
        n = self.units[i]
        a = n["attributes"]
        return dict(id=i,article=a["article_no"],quote=a["source_quote"],
                    context=a["full_specification"],external_pending=n["parent"] in self.external)

    def evidence(self,a,*,scene=None,audit=None):
        # Preserve complete source spans; never turn a stitched query into a quotation.
        quotes=[a["quote"]]+[a[k].get("quote") for k in (*SLOTS,*FIELDS)]
        quotes += [e["quote"] for e in a.get("context_evidence",[])]
        quotes=list(dict.fromkeys(q for q in quotes if q))
        quotes=[q for q in quotes if not any(q != other and q in other for other in quotes)]
        if scene is not None:
            quotes.sort(key=lambda q:scene.find(q))
        role_ids = {r for k in SLOTS for r in a[k]["roles"]}
        query = "\n".join(quotes)+"\n"+" ".join(filter(None,[
            a.get("action_detail",a["action"]),
            *(self.roles[r] for r in sorted(role_ids)),
            *(a[k]["value"] for k in FIELDS)]))
        seeds = self.ranker.rank(query,7,a)
        if audit is not None:
            audit.update(version="evidence-v1",source_spans=quotes,query=query,
                         expanded_query=expand(query),seed_ids=list(seeds))
        # 明示竞合路径；这些是检索提示，适用性留给判断阶段。
        parents = []
        receiver=a["receiver_role"]
        independent=a["action"]=="向其他处理者提供" or (receiver["state"]=="确定" and "other_handler" in receiver["roles"])
        entrusted=a["action"] in ("委托处理","转委托") or (receiver["state"]=="确定" and "entrusted" in receiver["roles"])
        ambiguous=not (independent or entrusted) and (a["action"]=="提供" or
                  bool(set(receiver["roles"]) & {"entrusted","other_handler"}))
        if independent or ambiguous:
            parents.append("23.p1")
        if entrusted or ambiguous:
            parents.extend(("21.p1","21.p2"))
        if a["action"]=="转委托":
            parents.append("21.p3")
        if a["consent_form"]["value"] or "23.p1" in parents:
            parents += ["13.p2"]
        reasons={i:"ranked" for i in seeds}
        for p in parents:
            for i in self.siblings["pipl_2021.art"+p]:
                reasons.setdefault(i,"related_condition")
        for i in list(reasons):
            for sibling in self.siblings[self.units[i]["parent"]]:
                reasons.setdefault(sibling,"same_paragraph")
        # Resolve one explicit reference hop against real hierarchy edges.
        # IDs for article nodes are not prefixed by chapter/section IDs.
        sources=set(reasons)
        for ref in self.refs:
            if sources.intersection(ref["source_unit_ids"]):
                for target in ref["target_ids"]:
                    members=self.descendants[target]
                    if self.nodes[target]["kind"] in ("chapter","section"):
                        members=self.ranker.rank(query,3,a,members)
                    for i in members:
                        reasons.setdefault(i,"reference:"+ref["id"])
        docs=[{**self.provision(i),"retrieved_by":why} for i,why in reasons.items()]
        if audit is not None:
            audit["candidates"]=docs
        return docs
