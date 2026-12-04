"""CI vocabulary shared by extraction, validation and retrieval."""
SLOTS = ("sender_role", "receiver_role", "subject_role")
FIELDS = ("transmitted_attribute", "purpose", "consent_form", "legal_basis")
ACTIONS = "收集 存储 使用 加工 传输 提供 公开 删除 委托处理 转委托 共同处理 向其他处理者提供 向境外提供 转移 查阅 复制 更正 撤回同意 告知 投诉 其他".split()
STATUSES = ("满足", "未满足", "信息不足", "不适用")


