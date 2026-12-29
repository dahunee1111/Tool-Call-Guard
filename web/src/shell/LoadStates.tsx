import type { Build } from "../build.ts";
import { Button } from "../parts/Action.tsx";
import styles from "./LoadStates.module.css";
import { Notice } from "./Notice.tsx";

export function Loading() {
  return (
    <div className={styles.loading} aria-busy="true">
      <strong>기록을 불러오는 중입니다.</strong>
      <span className={styles.bar} />
      <span className={styles.bar} />
      <span className={styles.bar} />
    </div>
  );
}

export function LoadFailed({ build, onRetry }: { build: Build; onRetry: () => void }) {
  const retry = (
    <Button before="again" onClick={onRetry}>
      다시 시도
    </Button>
  );
  if (build.kind === "snapshot") {
    return (
      <Notice icon="notLoaded" title="기록을 불러오지 못했습니다" action={retry}>
        사이트의 파일을 받지 못했습니다. 연결을 확인하고 다시 시도해 주세요.
      </Notice>
    );
  }
  return (
    <Notice icon="noServer" title="가드 서버에 닿지 못했습니다" action={retry}>
      <code>{build.server === "" ? window.location.origin : build.server}</code>에서 답이 없습니다. docker compose로 띄운 서버가
      켜져 있는지 확인해 주세요.
    </Notice>
  );
}
