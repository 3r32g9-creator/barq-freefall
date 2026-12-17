import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from addressing import Addressing
def test_wake_and_window_and_others():
    now=[0.0]; a=Addressing(clock=lambda: now[0])
    assert a.check("افتح المتصفح")[0] is False          # to someone else / no wake
    ok,cmd=a.check("يا رع افتح المتصفح"); assert ok and cmd=="افتح المتصفح"
    now[0]=10; assert a.check("وكمان اقفل التبويب")[0] is True   # follow-up window
    now[0]=100; assert a.check("روح هات العيش")[0] is False      # window expired, not directed
    ok,cmd=a.check("freefall open chrome"); assert ok and cmd=="open chrome"
if __name__=="__main__":
    test_wake_and_window_and_others(); print("addressing ok")
