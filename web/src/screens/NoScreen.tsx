import { ArrowLink } from "../parts/Action.tsx";
import { Notice } from "../shell/Notice.tsx";

export function NotFound() {
  return (
    <Notice icon="noAddress" title="없는 주소입니다" action={<ArrowLink to="/">개요로 가기</ArrowLink>}>
      주소가 바뀌었거나 잘못 들어왔습니다.
    </Notice>
  );
}

export function OpsOnSnapshot() {
  return (
    <Notice icon="notHere" title="이 화면은 공개 사이트에 없습니다" action={<ArrowLink to="/">개요로 가기</ArrowLink>}>
      운영 화면은 docker compose로 띄운 가드 서버에 붙었을 때만 열립니다. 여는 방법은 저장소의 README에 있습니다.
    </Notice>
  );
}
