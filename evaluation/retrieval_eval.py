"""Run from project root: python -m evaluation.retrieval_eval"""
from pipl.retrieval import Library
from pipl.ranking import BM25


def legacy(lib):
    docs={}
    for i,n in lib.units.items():
        roles=set().union(*lib.ranker.bound.get(i,{}).values())
        docs[i]=n["text"]+" "+n["attributes"]["full_specification"]+" "+" ".join(sorted(lib.roles[r] for r in roles))
    index=BM25(docs)
    def search(query,limit):
        scores=index.scores(query)
        return sorted((i for i in scores if scores[i]>0),key=lambda i:(-scores[i],i))[:limit]
    return search

# Whole-case gold sets contain the principal retrieval targets, not exhaustive legal opinions.
CASES = [
 ("学习平台","体验店替学员登记手机号并开通账号。平台登录时必须填写职业、学龄和中英文名，不能跳过。平台称为推荐课程所必需，学员质疑过度收集。学员后来请求查阅、复制其个人信息，平台只给了模糊的系统截图。",{6,16,45}),
 ("承包商退出","合作期间云服务商按零售商约定整理会员电话。合同终止以后，云服务商仍保存旧备份。零售商要求返还并删除，云服务商称副本要留下用来核对结算。",{21}),
 ("营销合作","平台将会员号码交给自行决定营销目的和方式的合作公司。用户只接受平台通用协议。合作公司随后改做新的推广，会员询问接收方身份及是否取得个人单独同意。",{23}),
 ("儿童健康","学校组织线上报名，登记十二岁儿童的病历和联系方式。家长只从班级群看到通知，报名页面也没请父母授权。主办方称收集健康状况有助于安排活动。",{28,29,31}),
 ("境外托管","供应商计划在境外服务器存储用户档案，客服称仍由境内团队提供服务。采购部门提到与境外接收方签订标准合同，但用户询问境外接收方的联系方式以及是否要单独同意。",{38,39}),
 ("安全事件","员工误把客户名单挂到公共链接，外部人员已经下载。企业撤掉链接后打算照常营业。客户问个人信息泄露后谁应该得到通知、如何及时补救。",{57}),
 ("个性化价格","电商根据浏览记录给老用户标高价，用自动化决策做交易定价和个性化推送。用户在设置里找不到关闭个性化推荐的入口，希望有便捷的拒绝方式。",{24}),
 ("亲属申请","平台收到查阅账户资料的请求，账户持有人已经死亡。申请者称是死者的近亲属，要求为自身合法利益取得其记录。客服担心死者生前另有安排。",{49}),
 ("目的完成","活动报名早已结束，原定用途已经实现。举办方还留着所有联系方式；有人撤回授权并要求删除，举办方说服务器上无法彻底删除。",{15,47}),
 ("合并与接收","甲公司分立后把客户资料转给新成立的乙公司，没有告知接收方名称及联系方式。新公司想把这些资料用于不同的营销目的，询问是否应当重新取得同意。",{22}),
]
# Repeated background describes litigation, not additional target processing activities.
BACKGROUND="双方在第一次沟通时均表示要查清具体情况。代理人整理了双方往来邮件、客服记录以及此前提交的书面答复，说明这些材料形成的先后顺序。对于时间线中的个别表述双方仍有分歧，现提交资料请核对。"

def score(search,cases=CASES):
    results=[]
    for label,scene,gold in cases:
        query=BACKGROUND+scene+BACKGROUND
        ids=search(query,7)
        articles=[int(i.split(".art")[1].split(".")[0]) for i in ids]
        hits=gold.intersection(articles)
        first=next((1/n for n,a in enumerate(articles,1) if a in gold),0)
        results.append((label,len(hits)/len(gold),first,articles))
    return results

# Contrastive CI probes: change only the focal action and parties against a shared narrative.
PROBES=[
 ("接收方告知","向其他处理者提供","handler","other_handler","未另行告知接收方联系方式",{"23.p1.u1"}),
 ("同意手续","向其他处理者提供","handler","other_handler","未取得个人单独同意",{"23.p1.u2"}),
 ("受托终止","删除","entrusted","handler","受托合同终止后返还或删除，不再保留",{"21.p2.u3","21.p2.u4"}),
 ("查阅副本","复制","handler","subject","依个人请求提供个人信息副本",{"45.p2.u1","45.p1.u1"}),
 ("指定迁移","转移","handler","designated","个人要求向其指定的处理者转移资料",{"45.p3.u1"}),
 ("亲属权利","查阅","relative","handler","死者近亲属行使查阅权",{"49.p1.u1"}),
]
def probe_scores(lib,hybrid=True):
    from pipl.ci import SLOTS,FIELDS
    old=legacy(lib)
    for label,action,sender,receiver,purpose,gold in PROBES:
        clause=BACKGROUND+"公司要向合作方交付文件，客户要求核实用途。"+purpose+"。"+BACKGROUND
        a={"quote":clause,"action":action,**{k:{"value":None} for k in FIELDS}}
        for k,r in zip(SLOTS,(sender,receiver,"subject")):
            a[k]={"roles":[r],"state":"确定"}
        a["purpose"]["value"]=purpose
        query=" ".join([clause,action,*(lib.roles[r] for r in sorted({sender,receiver,"subject"})),purpose])
        def result(ids):
            ranks=[j for j,i in enumerate(ids,1) if i.split(".art")[1] in gold]
            return (1/ranks[0] if ranks else 0,len(ranks)/len(gold))
        yield label,result(old(query,7)),result(lib.ranker.rank(query,7,a,hybrid=hybrid))

if __name__=="__main__":
    lib=Library()
    for name,search in [("legacy",legacy(lib)),("previous",lambda q,k:lib.ranker.rank(q,k,hybrid=False)),("hybrid",lib.search)]:
        rows=score(search)
        print(name, "coverage@7",round(sum(x[1] for x in rows)/len(rows),3),"MRR@7",round(sum(x[2] for x in rows)/len(rows),3))
        for label,c,r,ids in rows:print(label,round(c,2),ids)
    rows=list(probe_scores(lib))
    print("Unit probes (MRR@7, coverage@7)")
    for row in rows: print(*row)
    for col in (1,2): print("mean",tuple(round(sum(row[col][k] for row in rows)/len(rows),3) for k in (0,1)))
    for name,fn in [("old",legacy(lib)),("previous",lambda q,k:lib.ranker.rank(q,k,hybrid=False)),("hybrid",lib.search)]:
        rows=score(fn)
        print(name,"principal-article precision@7",round(sum(sum(a in case[2] for a in r[3])/7 for r,case in zip(rows,CASES))/len(rows),3))
    # Additional topics kept outside the original development cases.
    extra=[
        ("人事管理","人事部门按集体合同和依法制定的劳动规章处理考勤。员工询问公司凭什么处理这些记录。",{13}),
        ("柜台摄像","商场入口放了摄像头用于公共安全，现场没有设置提示标识，后续又想拿影像做宣传。",{26}),
        ("公开信息","企业从个人自行公开的主页整理联系方式。当事人已经明确拒绝继续处理，业务人员仍然使用。",{27}),
        ("负责人","某机构处理的个人信息达到规定数量，准备指定个人信息保护负责人负责监督，咨询是否要公布联系方式。",{52}),
        ("监督要求","大型互联网平台用户数量巨大、业务复杂，希望明确平台内商家处理顾客资料的规则以及独立监督机构如何组成。",{58}),
    ]
    for name,fn in [("previous",lambda q,k:lib.ranker.rank(q,k,hybrid=False)),("hybrid",lib.search)]:
        rows=score(fn,extra)
        precision=sum(sum(a in c[2] for a in row[3])/7 for c,row in zip(extra,rows))/len(rows)
        print(name,"additional P@7 / coverage@7 / MRR@7",tuple(round(v,3) for v in
            (precision,sum(r[1] for r in rows)/len(rows),sum(r[2] for r in rows)/len(rows))))

