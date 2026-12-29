import { useLocation } from "react-router";
import { Button } from "../parts/Action.tsx";
import { tabName } from "../shell/tabs.ts";
import { Notice } from "../shell/Notice.tsx";
import { Plain, Screen } from "./Screen.tsx";

/** 화면을 그리다가 예외가 났을 때. 머리띠와 바닥글은 남는다. 예외는 React가 console.error로 적는다. */
export function Broken() {
  const { pathname } = useLocation();
  const reload = (
    <Button
      before="again"
      onClick={() => {
        window.location.reload();
      }}
    >
      새로 고침
    </Button>
  );
  return (
    <Screen name={tabName(pathname)}>
      <Plain>
        <Notice icon="notDrawn" title="화면을 그리지 못했습니다" action={reload}>
          받은 기록이 이 화면이 아는 모양과 다릅니다. 새로 고쳐도 같으면 사이트와 기록의 버전이 서로 다른 것입니다.
        </Notice>
      </Plain>
    </Screen>
  );
}
