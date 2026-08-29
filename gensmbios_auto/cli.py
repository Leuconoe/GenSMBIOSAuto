"""Command-line entrypoint for GenSMBIOSAuto."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from . import __version__
from .checker import (
    DEFAULT_LOCAL_LLM_MODEL,
    DEFAULT_LOCAL_LLM_URL,
    LOCAL_LLM_API_KEY_ENV,
    AppleSerialChecker,
    ManualCaptchaSolver,
    OpenAICompatibleCaptchaSolver,
    RequestPacer,
)
from .generator import MacSerialGenerator
from .models import (
    AcceptancePolicy,
    ConfigurationError,
    GenerationError,
    GenSmbiosAutoError,
    NoAcceptableSerialError,
    VerificationError,
    WorkflowResult,
)
from .workflow import AttemptEvent, find_acceptable_serial


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("1 이상의 정수를 입력하세요.")
    return parsed


def non_negative_int(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("0 이상의 정수여야 합니다.")
    return parsed


def non_negative_float(value: str) -> float:
    parsed = float(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("0 이상의 숫자여야 합니다.")
    return parsed


def positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("0보다 큰 숫자여야 합니다.")
    return parsed


def confidence(value: str) -> float:
    parsed = float(value)
    if not 0 <= parsed <= 1:
        raise argparse.ArgumentTypeError("0에서 1 사이 숫자여야 합니다.")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gensmbios-auto",
        description="GenSMBIOS 후보를 만들고 Apple 상태 정책을 만족할 때까지 검증합니다.",
    )
    parser.add_argument("model", help="SMBIOS 모델 (예: iMac19,1)")
    parser.add_argument(
        "--policy",
        choices=[policy.value for policy in AcceptancePolicy],
        default=AcceptancePolicy.SAFE_UNUSED.value,
        help="수락 정책 (기본: safe-unused)",
    )
    parser.add_argument("--macserial", type=Path, help="macserial 실행 파일 경로")
    parser.add_argument(
        "--macserial-arg",
        action="append",
        default=[],
        help="macserial에 추가 전달할 인자",
    )
    parser.add_argument(
        "--max-candidates",
        type=non_negative_int,
        default=0,
        help="후보 상한, 0은 무제한",
    )
    parser.add_argument(
        "--checker-retries",
        type=non_negative_int,
        default=3,
        help="동일 후보의 일시 오류 재시도 횟수",
    )
    parser.add_argument(
        "--candidate-delay",
        type=non_negative_float,
        default=10.0,
        help="새 후보 사이 대기 초",
    )
    parser.add_argument(
        "--retry-delay",
        type=non_negative_float,
        default=30.0,
        help="검증 재시도 기본 대기 초",
    )
    parser.add_argument(
        "--captcha-delay",
        type=non_negative_float,
        default=5.0,
        help="CAPTCHA 재시도 사이 대기 초",
    )
    parser.add_argument(
        "--captcha-mode",
        choices=("manual", "local-llm"),
        default="manual",
        help="CAPTCHA 해결 방식 (기본: manual)",
    )
    parser.add_argument(
        "--llm-url",
        default=DEFAULT_LOCAL_LLM_URL,
        help=(
            "local-llm 모드의 OpenAI 호환 Base URL "
            f"(기본: {DEFAULT_LOCAL_LLM_URL}; LM Studio는 http://localhost:1234/v1)"
        ),
    )
    parser.add_argument(
        "--llm-model",
        default=DEFAULT_LOCAL_LLM_MODEL,
        help=f"local-llm 모드의 비전 모델 이름 (기본: {DEFAULT_LOCAL_LLM_MODEL})",
    )
    parser.add_argument(
        "--llm-api-key",
        default=None,
        help=f"local-llm 서버 API 키 (선택, 기본: {LOCAL_LLM_API_KEY_ENV} 환경 변수)",
    )
    parser.add_argument(
        "--min-solve-time",
        type=non_negative_float,
        default=8.0,
        help=(
            "CAPTCHA 수신 후 답을 제출하기까지 최소 대기 초 (기본: 8). "
            "Apple은 약 6초 이내 제출을 자동화로 보고 거부합니다."
        ),
    )
    parser.add_argument(
        "--captcha-budget",
        type=positive_int,
        default=8,
        help="10분당 허용할 CAPTCHA 요청 수 (기본: 8). 초과 시 자동 대기 — IP 차단 예방",
    )
    parser.add_argument(
        "--captcha-attempts",
        type=positive_int,
        default=3,
        help="한 검증 세션에서 시도할 CAPTCHA 개수 (기본: 3)",
    )
    parser.add_argument(
        "--save-captchas",
        nargs="?",
        const="results/captcha",
        default=None,
        metavar="DIR",
        help="CAPTCHA 이미지를 답·판정과 함께 저장 (기본 폴더: results/captcha)",
    )
    parser.add_argument(
        "--unattended",
        action="store_true",
        help=(
            "무인 모드: 일시 오류(CAPTCHA·rate limit·서비스 오류) 시 같은 후보를 "
            "--checker-retries회 재시도하고, 그래도 실패하면 중단 없이 180초 대기 후 다음 후보로"
        ),
    )
    parser.add_argument(
        "--timeout", type=positive_float, default=10.0, help="Apple HTTP timeout 초"
    )
    parser.add_argument(
        "--solver-confidence",
        type=confidence,
        default=0.25,
        help="자동 인식 답을 제출할 최소 신뢰도 0..1 (local-llm)",
    )
    parser.add_argument("--json", action="store_true", help="최종 결과를 JSON으로 출력")
    parser.add_argument("--quiet", action="store_true", help="진행 로그 숨김")
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    return parser


def mask_serial(serial: str) -> str:
    if len(serial) <= 4:
        return "*" * len(serial)
    return f"{serial[:2]}{'*' * (len(serial) - 4)}{serial[-2:]}"


def render_human(result: WorkflowResult) -> str:
    smbios = result.smbios
    return "\n".join(
        (
            "정책을 만족하는 SMBIOS를 찾았습니다.",
            f"ProductName:        {smbios.product_name}",
            f"SystemSerialNumber: {smbios.system_serial}",
            f"MLB:                {smbios.mlb}",
            f"SystemUUID:         {smbios.system_uuid}",
            f"ROM:                {smbios.rom}",
            f"AppleStatus:        {result.check.status.value}",
            f"Policy:             {result.policy.value}",
            f"CandidateAttempts:  {result.candidate_attempts}",
        )
    )


def build_solver(
    mode: str,
    *,
    stderr: TextIO = sys.stderr,
    llm_url: str | None = None,
    llm_model: str | None = None,
    llm_api_key: str | None = None,
):
    """Map a --captcha-mode value to a solver instance."""
    if mode == "manual":
        return ManualCaptchaSolver(output=stderr)
    if mode == "local-llm":
        return OpenAICompatibleCaptchaSolver(
            base_url=llm_url, model=llm_model, api_key=llm_api_key
        )
    raise ValueError(f"알 수 없는 CAPTCHA 모드: {mode}")


def run(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO = sys.stdout,
    stderr: TextIO = sys.stderr,
) -> int:
    args = build_parser().parse_args(argv)
    try:
        generator = MacSerialGenerator(
            macserial=args.macserial,
            extra_args=args.macserial_arg,
        )
        solver = build_solver(
            args.captcha_mode,
            stderr=stderr,
            llm_url=args.llm_url,
            llm_model=args.llm_model,
            llm_api_key=args.llm_api_key,
        )
        checker = AppleSerialChecker(
            solver=solver,
            timeout=args.timeout,
            captcha_delay=args.captcha_delay,
            captcha_attempts=args.captcha_attempts,
            min_solve_seconds=args.min_solve_time,
            min_solver_confidence=args.solver_confidence,
            log=None if args.quiet else (lambda message: print(f"  · {message}", file=stderr)),
            capture_dir=args.save_captchas,
            pacer=RequestPacer(captcha_budget=args.captcha_budget),
        )

        def report(event: AttemptEvent) -> None:
            if not args.quiet:
                print(
                    f"[후보 {event.candidate_attempt}/검증 {event.check_attempt}] "
                    f"{mask_serial(event.smbios.system_serial)}: "
                    f"{event.result.status.value} - {event.result.message}",
                    file=stderr,
                )

        result = find_acceptable_serial(
            generator=generator,
            checker=checker,
            model=args.model,
            policy=AcceptancePolicy(args.policy),
            max_candidates=args.max_candidates,
            checker_retries=args.checker_retries,
            unattended=args.unattended,
            candidate_delay=args.candidate_delay,
            retry_delay=args.retry_delay,
            on_attempt=report,
        )
        if args.json:
            print(
                json.dumps(result.to_dict(), ensure_ascii=False, indent=2), file=stdout
            )
        else:
            print(render_human(result), file=stdout)
        return 0
    except KeyboardInterrupt:
        print("사용자가 작업을 중단했습니다.", file=stderr)
        return 130
    except ConfigurationError as exc:
        print(f"설정 오류: {exc}", file=stderr)
        return 2
    except GenerationError as exc:
        print(f"생성 오류: {exc}", file=stderr)
        return 3
    except VerificationError as exc:
        print(f"검증 오류: {exc}", file=stderr)
        return 4
    except NoAcceptableSerialError as exc:
        print(f"검색 종료: {exc}", file=stderr)
        return 5
    except GenSmbiosAutoError as exc:
        print(f"오류: {exc}", file=stderr)
        return 1


def main() -> None:
    raise SystemExit(run())
