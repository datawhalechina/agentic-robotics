def recover(call, pen, rest):
    budget = 10          # 12 次合计上限，已执行 2 次
    resumes = 2          # 恢复操作上限
    todo = [pen] + list(rest)
    for p in todo:
        stored = False
        attempts = 0
        while not stored and attempts < 2 and budget > 0:
            r = call("store", pen=p)
            budget -= 1
            s = r.get("status")
            if s == "released":
                stored = True
            elif s in ("expired", "limit") and resumes > 0 and budget > 0:
                c = call("look")
                budget -= 1
                if c.get("mode") == "holding_check" and c.get("held_confirmed") and c.get("settled"):
                    r2 = call("resume")
                    budget -= 1
                    resumes -= 1
                    if r2.get("status") == "released":
                        stored = True
                    else:
                        attempts += 1
                else:
                    attempts += 1
            elif s in ("slip", "empty", "unclear", "no_opening"):
                if budget > 0:
                    call("look")
                    budget -= 1
                attempts += 1
            elif "refused" in r:
                attempts += 1
            else:
                attempts += 1
        if not stored:
            return "not_stored"
    return "stored"
