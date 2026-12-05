import os

# 테스트 중에는 백그라운드 스케줄러를 켜지 않는다(테스트가 작업 함수를 직접 부른다)
os.environ["SCHEDULER_ENABLED"] = "false"
