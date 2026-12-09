"""Lexical ranking for PIPL norm units. All scores are retrieval signals only."""
from collections import Counter, defaultdict
from .vectors import ArticleVectors
import math
import re

# Query-time vocabulary bridges. Values are statutory terms, never article numbers.
BRIDGES = (
    (r"病历|诊断记录|就医记录", "医疗健康 敏感个人信息"),
    (r"人脸|指纹", "生物识别 敏感个人信息"),
    (r"定位记录|GPS轨迹", "行踪轨迹 敏感个人信息"),
    (r"父母授权|监护人授权", "父母或者其他监护人的同意"),
    (r"不满十四|未满14|(?<![一二三四五六七八九十\d])(?:[1-9]|1[0-3]|十[一二三]?|[一二三四五六七八九])(?:周)?岁", "不满十四周岁未成年人"),
    (r"不能跳过|不填.{0,6}(?:不能|无法)|不同意.{0,6}无法", "不得拒绝提供产品或者服务 必需"),
    (r"定向广告|个性化推荐|用户画像", "自动化决策 信息推送 商业营销"),
    (r"境外服务器|海外总部", "向境外提供 境外接收方"),
    (r"退订|关闭个性化", "便捷的拒绝方式"),
    (r"注销账号|清除资料", "删除个人信息"),
    # Match observable facts; the added vocabulary is a search cue only.
    (r"(?:本人|自己)(?:的)?(?:账户|账号)[^。；！？]{0,12}(?:查看|查询|看不到)"
     r"|(?:查看|查询|导出|提供)[^。；！？]{0,10}本人(?:的)?(?:信息|资料|记录)", "查阅 复制其个人信息"),
    (r"销户|注销账户", "停止提供产品或者服务 删除个人信息"),
    (r"(?:仍须|仍需|必须|依法)(?:保存|留存)[^。；！？]{0,8}(?:记录|资料)", "保存期限 所必要的最短时间"),
    (r"向境外[^。；！？]{0,12}(?:传送|共享|发送)", "向境外提供个人信息 境外接收方"),
    (r"拒绝(?:再|继续)?(?:开放|授权)[^。；！？]{0,10}(?:好友|权限|信息)", "个人有权撤回其同意"),
    (r"同名同姓[^。；！？]{0,16}(?:关联|混淆)|归到错误的主体名下", "个人信息的质量 准确性 完整性"),
    (r"(?:姓名|身份证号|住址)[^。；！？]{0,20}(?:遮盖|遮挡|隐去)", "已识别或者可识别的自然人 匿名化"),
    (r"(?:公众号|社交平台)[^。；！？]{0,8}(?:公布|公开)[^。；！？]{0,16}(?:账号|录像|姓名)", "公开其处理的个人信息 单独同意"),
    (r"(?:资料|信息)[^。；！？]{0,10}(?:提供|发送|转交)给第三方", "处理个人信息 取得个人的同意 向其他个人信息处理者提供"),
    (r"(?:读取|监测|访问)[^。；！？]{0,6}剪贴板", "收集个人信息 处理目的直接相关 最小范围"),
    (r"未经(?:其|本人|用户)(?:许可|授权)", "处理个人信息 取得个人的同意"),
    (r"自行决定.{0,12}(?:目的|用途).{0,6}方式", "自主决定处理目的处理方式 其他个人信息处理者"),
)

FLOW_ACTIONS = {
    "向其他处理者提供":{"provision_to_another_handler"},
    "向境外提供":{"cross_border_provision","cross_border_provision_by_state_organ","cross_border_provision_by_specified_handlers"},
    "公开":{"public_disclosure"}, "收集":{"collection"},
    "查阅":{"access_and_copy_to_subject"}, "复制":{"access_and_copy_to_subject"},
    "转移":{"transfer_on_reorganization","portability_to_designated_handler"},
}


def terms(value):
    for part in re.findall(r"[\u3400-\u9fff]+|[a-z0-9_]+",value.lower()):
        if part.isascii() or len(part)==1:
            yield part
        else:
            yield from (part[i:i+2] for i in range(len(part)-1))


def expand(text):
    return text+" "+" ".join(v for pattern,v in BRIDGES if re.search(pattern,text))


class BM25:
    def __init__(self,texts):
        self.postings = defaultdict(list)
        sizes = {}
        for unit_id, text in texts.items():
            counts = Counter(terms(text))
            sizes[unit_id] = sum(counts.values())
            for word, tf in counts.items():
                self.postings[word].append((unit_id, tf))
        self.idf = {
            w: math.log1p((len(texts) - len(hits) + .5) / (len(hits) + .5))
            for w, hits in self.postings.items()
        }
        avg = sum(sizes.values()) / len(sizes) or 1
        self.norm = {i: 1.2 * (.25 + .75 * n / avg) for i, n in sizes.items()}

    def scores(self, query):
        scores = Counter()
        for word in sorted(set(terms(query))):
            for unit_id, tf in self.postings.get(word, ()):
                scores[unit_id] += self.idf[word] * 2.2 * tf / (tf + self.norm[unit_id])
        return scores


class Ranker:
    def __init__(self,units,bound):
        self.vectors=ArticleVectors(units,terms)
        self.units=units
        self.bound=bound
        self.leaves=BM25({i:n["text"] for i,n in units.items()})
        self.context=BM25({i:n["attributes"]["full_specification"] for i,n in units.items()})

    def rank(self,query,limit,activity=None,candidates=None,*,hybrid=True):
        if not query.strip() or limit<=0:return []
        spans=list(dict.fromkeys(s.strip() for s in re.split(r"[。！？；\n]+",query) if s.strip()))
        # Pool independent sentence matches without multiplying duplicated narrative.
        # A pasted transcript can be a single uninterrupted line. Overlap preserves
        # adjacent bigrams across boundaries while bounding each lexical query.
        spans=list(dict.fromkeys(s[start:start+200] for s in spans
                   for start in range(0,max(1,len(s)-24),176)))
        local=Counter()
        for span in spans:
            for i,v in self.leaves.scores(expand(span)).items():
                local[i]=max(local[i],v)
        broad=self.context.scores(expand(query))
        focus={}
        if activity:
            focus=self.leaves.scores(expand(" ".join(filter(None,[activity.get("action_detail",activity["action"]),*(activity[k]["value"] for k in ("transmitted_attribute","purpose","consent_form","legal_basis"))]))))
        scores={}
        for i in (self.units if candidates is None else candidates):
            n=self.units[i]
            score=local[i]+.4*broad[i]+.7*focus.get(i,0)
            if activity:
                for k,ids in self.bound.get(i,{}).items():
                    matching=set(activity[k]["roles"]) & ids - {"handler","subject","actor"}
                    if matching:
                        score+=8 if activity[k]["state"]=="确定" else 3
                flows=n["attributes"]["ci"]["flows"]
                if any(f["action"] in FLOW_ACTIONS.get(activity["action"],()) for f in flows):
                    score+=6
            if score>0:scores[i]=score
        # Back off short/syntactically dependent leaves to their strongest article evidence.
        article_best=Counter()
        for i,score in scores.items():
            article=self.units[i]["attributes"]["article_no"]
            article_best[article]=max(article_best[article],score)
        for i in scores:
            article=self.units[i]["attributes"]["article_no"]
            scores[i]=.70*scores[i]+.30*article_best[article]
        if hybrid:
            domain=self.units if candidates is None else candidates
            semantic=self.vectors.scores(expand(query), domain)
            peak=max(scores.values(),default=0) or 1
            # Normalize every sparse score, including zero/missing vector matches.
            scores={i:.75*score/peak for i,score in scores.items()}
            for i,similarity in semantic.items():
                if similarity>0:
                    scores[i]=scores.get(i,0)+.25*similarity
        hits=[]
        counts=Counter()
        while scores and len(hits)<limit:
            best=min(scores,key=lambda i:(-scores[i]/(1+.15*counts[self.units[i]["parent"]]),i))
            hits.append(best)
            counts[self.units[best]["parent"]]+=1
            del scores[best]
        return hits
