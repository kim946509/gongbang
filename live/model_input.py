"""Reject recognizable credential literals in the serialized input before model execution."""
import re


_CREDENTIAL = re.compile(
    r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"
    r"|\bgithub_pat_[A-Za-z0-9_]{22,}"
    r"|\bgh[pousr]_[A-Za-z0-9]{30,}"
    r"|\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{32,}"
    r"|\bxox[baprs]-[A-Za-z0-9-]{20,}"
    r"|\b(?i:Bearer)[ \t]+[a-zA-Z0-9._~+/=-]{24,}"
)


class SensitiveInputError(ValueError):
    pass


def checked_model_input(prompt):
    if _CREDENTIAL.search(prompt):
        raise SensitiveInputError("질문이나 참고 자료에 인증 정보로 보이는 값이 있어 전송을 중단했습니다. 값을 가린 뒤 다시 보내세요.")
    return prompt
