import { Button } from "../parts/Action.tsx";

/** 문서를 다시 받는 단추. */
export function Reload() {
  return (
    <Button
      before="again"
      onClick={() => {
        window.location.reload();
      }}
    >
      새로 고침
    </Button>
  );
}
