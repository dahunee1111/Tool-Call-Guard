/**
 * 그림 기호 (docs/design-reference/README.md "그림 기호"의 표). 화면은 쓰는 곳의 이름으로 부른다.
 * 쓰는 기호만 이름으로 가져와야 묶음에 나머지가 들어가지 않는다. 새 화면이 쓰는 기호는 그 화면을 만들 때 더한다.
 */
import {
  ArrowRight, Ban, Bot, ChartColumn, Check, ChevronDown, ChevronRight, CircleCheck, CircleQuestionMark, CircleX, Clapperboard, Clock, CloudOff, CodeXml, Compass,
  CornerDownLeft, Cpu, Database, ExternalLink, Eye, FileQuestionMark, FileText, FlaskConical, Gauge, Hand, Hash, History, Inbox, Info, KeyRound, Languages, List, ListChecks, ListX, Lock,
  Luggage, MessageSquare, PenLine, Plane, Play, Receipt, RefreshCw, Repeat, RotateCcw, Route, RouteOff, ScrollText, Search, SearchX, ServerOff, ShieldCheck, ShieldExclamationPoint,
  SquarePen, SquareTerminal, Tags, Target, Ticket, Timer, TriangleExclamationPoint, Undo2, User, UserCheck, UserPen, Wrench, X, type LucideIcon,
} from "lucide-react";

export const ICONS = {
  // 어디서나
  guard: ShieldCheck,
  outside: ExternalLink,
  onward: ArrowRight,
  developer: CodeXml,

  // 개요
  openRuns: ScrollText,
  example: Ticket,
  next: ChevronRight,
  covered: ShieldCheck,
  recovery: Route,
  goldCalls: Target,
  caution: TriangleExclamationPoint,
  user: User,
  agent: Bot,
  tool: Wrench,
  writesOnly: SquarePen,
  notRun: Ban,
  airline: Plane,
  decidedFirst: ListChecks,
  frozenCode: Hash,
  testOnce: FlaskConical,
  published: FileText,
  spend: Receipt,
  demo: Clapperboard,
  play: Play,
  demoCommand: SquareTerminal,
  approvalQueue: Inbox,
  personDecides: UserCheck,

  // 결과
  passRate: Gauge,
  failures: SearchX,
  uncovered: ShieldExclamationPoint,
  table: List,
  ranAnyway: TriangleExclamationPoint,
  expectation: CircleCheck,
  agentModel: Cpu,
  repeats: Repeat,
  interval: ChartColumn,

  // 실행 기록
  fixed: CircleCheck,
  lost: RouteOff,
  ranUnguarded: Eye,
  undecided: CircleQuestionMark,
  choose: ChevronDown,
  messages: MessageSquare,
  writes: SquarePen,
  blocked: Ban,
  replans: RefreshCw,
  wouldBlock: Eye,
  duration: Clock,
  language: Languages,
  toolResult: CornerDownLeft,
  folded: ChevronRight,
  unfolded: ChevronDown,
  passed: CircleCheck,
  failed: CircleX,

  // 게이트. 판정 카드는 passed, blocked, undecided를 쓴다
  blocksRight: CircleCheck,
  baggageChange: Luggage,
  flightChange: Plane,
  cancellation: Undo2,
  booking: Ticket,
  wrongRefusal: Hand,
  wrongArgument: PenLine,
  omission: ListX,

  // 한계
  experiment: FlaskConical,
  document: FileText,
  fewTasks: ListChecks,
  classified: Tags,
  stored: Database,
  searchable: Search,

  // 안내 상자와 그 단추
  notLoaded: CloudOff,
  noServer: ServerOff,
  notDrawn: TriangleExclamationPoint,
  noTrial: FileQuestionMark,
  noAddress: Compass,
  notHere: Lock,
  again: RotateCcw,
} satisfies Record<string, LucideIcon>;

export type IconName = keyof typeof ICONS;

/** 운영 화면만 쓰는 기호. 이름이 아니라 값으로 넘겨, 운영 화면이 없는 snapshot 빌드에는 들어가지 않는다. */
export const OPS_ICONS = {
  key: KeyRound,
  waiting: Inbox,
  recent: History,
  approver: UserPen,
  approve: Check,
  reject: X,
  remaining: Timer,
  info: Info,
} satisfies Record<string, LucideIcon>;

export type Drawable = IconName | LucideIcon;
