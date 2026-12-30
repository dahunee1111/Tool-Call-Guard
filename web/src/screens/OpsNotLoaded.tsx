import { Notice } from "../shell/Notice.tsx";
import { Reload } from "../shell/Reload.tsx";
import { Plain, Screen } from "./Screen.tsx";

/** 운영 화면의 파일을 받지 못했을 때. 이미지를 새로 만든 뒤 옛 index.html이 지워진 파일을 가리키면 생긴다. live 빌드에만 있다. */
export function OpsNotLoaded() {
  return (
    <Screen name="운영">
      <Plain>
        <Notice icon="notLoaded" title="운영 화면을 불러오지 못했습니다" action={<Reload />}>
          화면의 파일을 받지 못했습니다. 새로 고쳐도 같으면 가드 서버가 켜져 있는지 확인해 주세요.
        </Notice>
      </Plain>
    </Screen>
  );
}
