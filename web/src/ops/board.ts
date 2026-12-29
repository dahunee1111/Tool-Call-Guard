/** 운영 화면이 들고 있는 것: 마지막으로 받은 두 목록, 답을 기다리는 승인과 거절, 지금 시각. */
import type { ActivityOut, Approval, ApprovalsOut } from "../api/types.ts";
import type { Decision } from "./api.ts";
import { remainingOf } from "./rules.ts";

export interface Lists {
  approvals: ApprovalsOut;
  activity: ActivityOut;
}

export interface Board {
  /** waiting은 첫 답이 아직 없고 0.3초가 지나지 않은 때다. */
  status: "waiting" | "loading" | "failed" | "ready";
  lists: Lists | null;
  /** 목록을 받은 때와 지금. 둘 다 이 탭이 열린 뒤로 흐른 시간이고, 서버의 시각과 섞지 않는다. */
  receivedAt: number;
  clock: number;
  /** 누른 뒤 답을 기다리는 승인 항목. */
  acting: Readonly<Record<string, Decision>>;
}

export type Event =
  | { type: "slow" }
  | { type: "read"; lists: Lists; at: number }
  | { type: "unreachable" }
  | { type: "tick"; at: number }
  | { type: "pressed"; id: string; decision: Decision }
  | { type: "answered"; id: string; done: boolean };

export const EMPTY: Board = { status: "waiting", lists: null, receivedAt: 0, clock: 0, acting: {} };

export function reduce(board: Board, event: Event): Board {
  switch (event.type) {
    case "slow":
      return board.status === "waiting" ? { ...board, status: "loading" } : board;
    case "read":
      return { ...board, status: "ready", lists: keepActing(board, event.lists), receivedAt: event.at, clock: event.at };
    case "unreachable":
      return { ...board, status: "failed", lists: null };
    case "tick":
      return { ...board, clock: event.at };
    case "pressed":
      return { ...board, acting: { ...board.acting, [event.id]: event.decision } };
    case "answered": {
      const acting = Object.fromEntries(Object.entries(board.acting).filter(([id]) => id !== event.id));
      const lists = event.done ? without(board.lists, event.id) : board.lists;
      return { ...board, acting, lists };
    }
  }
}

function without(lists: Lists | null, id: string): Lists | null {
  if (lists === null) return null;
  return { ...lists, approvals: { ...lists.approvals, items: lists.approvals.items.filter((item) => item.approval_id !== id) } };
}

/** 답을 기다리는 사이에 읽은 목록에는 그 항목이 이미 없을 수 있다. 답이 올 때까지 탑승권을 제자리에 둔다. */
function keepActing({ lists: before, acting }: Board, lists: Lists): Lists {
  const items = [...lists.approvals.items];
  for (const [i, item] of (before?.approvals.items ?? []).entries()) {
    if (Object.hasOwn(acting, item.approval_id) && !items.some(({ approval_id }) => approval_id === item.approval_id)) items.splice(i, 0, item);
  }
  return { ...lists, approvals: { ...lists.approvals, items } };
}

/** 남은 밀리초. 답을 기다리는 동안에는 만료로 바꾸지 않는다. 결과는 답이 정한다. */
export const remainingOn = ({ lists, clock, receivedAt }: Board, { expires_at }: Approval) =>
  remainingOf(expires_at, lists?.approvals.now ?? "", Math.max(0, clock - receivedAt));
