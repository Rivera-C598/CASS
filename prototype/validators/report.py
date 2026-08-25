from pydantic import BaseModel, Field


class Finding(BaseModel):
    severity: str  # "ERROR" | "WARNING"
    category: str
    message: str


class ValidationReport(BaseModel):
    findings: list[Finding] = Field(default_factory=list)

    def add(self, severity: str, category: str, message: str) -> None:
        self.findings.append(Finding(severity=severity, category=category, message=message))

    @property
    def has_errors(self) -> bool:
        return any(f.severity == "ERROR" for f in self.findings)
