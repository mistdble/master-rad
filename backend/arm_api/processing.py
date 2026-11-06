from reqproc.systems.agentic import AgenticProcessor
from reqproc.systems.rule_based import RuleBasedProcessor


def build_processor(settings, config, provider=None):
    if settings.processor == "rule_based":
        return RuleBasedProcessor(config)
    if settings.processor == "openai":
        # Reuse the audited provider; API/SDK implementation stays in the thesis core.
        if provider is None:
            raise ValueError('AI processing requires a budgeted provider')
        return AgenticProcessor(
            config,
            provider,
        )
    raise ValueError("Unknown processor")


def make_draft(result,profile=None):
    # A template, not an AI-written answer or a promise that an issue is resolved.
    if profile and profile['reply_language']=='en':
        text='Thank you for your message. Your request has been received and is awaiting review.'
        if result.validation.missing_fields:
            text+=' Please provide more details so the team can review your request.'
        return text+ ('\n\n'+profile['reply_signature'] if profile['reply_signature'] else '')
    text=result.clarification_request or (
        "Hvala na prijavi. Zahtev je evidentiran i čeka pregled operatera."
    )
    return text+ ('\n\n'+profile['reply_signature'] if profile and profile['reply_signature'] else '')
