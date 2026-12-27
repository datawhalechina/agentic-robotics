"""下层：按控制周期执行一段动作，并决定它什么时候停下。

一段动作是一个函数 step，每个控制周期调用一次，给出这一个周期的指令。它不报告动作是否已经完成。
什么时候停下由这里管，有五种情况，记在 stopped_by 里：
condition 是满足了结束条件，limit 是到了执行上限，expired 是过了有效期，
interrupted 是途中的检查查到了问题，cancelled 是上层请求停止。
不论因为哪一种情况停下，下层都转为保持当时的姿态，并记下停下的原因、所用的时间和当时的姿态。
这个文件不知道机器人：一段动作、结束条件、途中查什么、怎样保持姿态，都由机器人这一份给。
机器人这一份另外要做一件事：每个控制周期调用一次 tick。
这是完整版，实验 6 讲的是这里的全部内容。
"""


class Lower:
    def __init__(self, now, hold):
        self.now = now          # 取时间的函数，用机器人的时间
        self.hold = hold        # 让机器人保持当时的姿态，返回当时的姿态
        self.action = None      # 正在执行的一段动作，没有时为 None
        self.report = None      # 最近一段动作停下时的报告，还没有停下过时为 None

    def start(self, step, done, limit, valid, checks=(), about=None):
        """开始一段动作。step 每个控制周期调用一次，done 是结束条件，limit 是执行上限，valid 是有效期，单位都是秒。

        checks 是途中的检查，每项是一个函数，查到问题时返回原因。about 说明这是哪一段动作，原样写进报告。
        """
        self.action = {"step": step, "done": done, "limit": limit, "valid": valid, "checks": checks, "about": about,
                       "started": self.now(), "renewed": self.now(), "cancelled": False}
        self.report = None

    def renew(self):
        """上层来过了：有效期从现在重新算起。"""
        if self.action:
            self.action["renewed"] = self.now()

    def stop(self):
        """上层请求停止。下层在下一个控制周期停下。"""
        if self.action:
            self.action["cancelled"] = True

    def tick(self):
        """每个控制周期调用一次：先看要不要停下，不停就让这段动作给出这一个周期的指令。"""
        action = self.action
        if action is None:
            return
        if action["cancelled"]:
            return self.end("cancelled")
        if action["done"]():
            return self.end("condition")
        if self.now() - action["started"] >= action["limit"]:
            return self.end("limit")
        if self.now() - action["renewed"] >= action["valid"]:
            return self.end("expired")
        for check in action["checks"]:
            cause = check()
            if cause:
                return self.end("interrupted", cause)
        action["step"]()

    def end(self, stopped_by, cause=""):
        """停下：保持当时的姿态，记下原因、所用的时间和当时的姿态。"""
        self.report = {"action": self.action["about"], "stopped_by": stopped_by, "cause": cause,
                       "seconds": round(self.now() - self.action["started"], 2), **self.hold()}
        self.action = None
