"""Platform-specific content builders. Each returns a dict of structured fields."""


from .variation_engine import opening_style, content_angle, call_to_action
from .hashtag_generator import generate_hashtags


def _topic(ctx):
    profile = ctx.get("brand_profile", {}) or {}
    idea = ctx.get("selected_idea", {}) or {}
    title = idea.get("title") or profile.get("company_name") or "our latest update"
    return title


def _hashtags(ctx):
    profile = ctx.get("brand_profile", {}) or {}
    idea = ctx.get("selected_idea", {}) or {}
    keywords = []
    ik = profile.get("industry_keywords") or ""
    keywords.extend([k.strip() for k in ik.split(",") if k.strip()])
    topic = _topic(ctx)
    return generate_hashtags(topic + " " + idea.get("notes", ""), keywords)


def _cta(ctx, seed):
    profile = ctx.get("brand_profile", {}) or {}
    voice = (profile.get("brand_voice") or "professional").lower()
    cta = call_to_action(seed)
    if voice == "casual":
        cta = cta.replace("Let us know", "Tell us")
    return cta


def build_linkedin(ctx):
    profile = ctx.get("brand_profile", {}) or {}
    idea = ctx.get("selected_idea", {}) or {}
    topic = _topic(ctx)
    seed = topic + "|linkedin"
    voice = (profile.get("brand_voice") or "professional").lower()
    opening = opening_style(seed, topic)
    if voice == "casual":
        opening = opening.replace("Here's why", "Quick thought on")
    default_notes = "This development connects directly to what we're building."
    body = (
        f"{opening}\n\n"
        f"The angle: {content_angle(seed)}.\n"
        f"{idea.get('notes') or default_notes}\n\n"
        f"Key takeaway: {topic} is worth watching, and we're integrating the lessons into our approach.\n\n"
        f"{_cta(ctx, seed)}"
    )
    tags = _hashtags(ctx)
    return {
        "content_title": f"LinkedIn: {topic}",
        "main_content": body,
        "content_angle": content_angle(seed),
        "hook": opening,
        "cta": _cta(ctx, seed),
        "hashtags": " ".join(tags),
        "media_concept": "Document carousel or single image with key stat",
        "platform_notes": "Professional tone, first-person, business-focused.",
    }


def build_instagram_reel(ctx):
    profile = ctx.get("brand_profile", {}) or {}
    idea = ctx.get("selected_idea", {}) or {}
    topic = _topic(ctx)
    seed = topic + "|reel"
    hook = opening_style(seed, topic)
    caption = (
        f"{hook}\n\n"
        f"{idea.get('notes') or topic} — behind the scenes.\n\n"
        f"{call_to_action(seed)}"
    )
    tags = _hashtags(ctx)
    return {
        "content_title": f"Reel: {topic}",
        "main_content": caption,
        "hook": hook,
        "script": f"Scene 1: Hook — {hook}\nScene 2: Show the work in 3 quick cuts.\nScene 3: Result + CTA.",
        "on_screen_text": topic.upper(),
        "voiceover": f"A quick look at {topic} and what it means for our customers.",
        "caption": caption,
        "cta": call_to_action(seed),
        "hashtags": " ".join(tags),
        "media_concept": "Vertical video, captions on-screen, 15-30s.",
        "platform_notes": "Hook in first 3 seconds; one tip only.",
    }


def build_instagram_story(ctx):
    topic = _topic(ctx)
    seed = topic + "|story"
    return {
        "content_title": f"Story: {topic}",
        "main_content": f"Story about {topic}.",
        "story_sequence": f"Slide 1: {opening_style(seed, topic)}\nSlide 2: Key insight.\nSlide 3: CTA.",
        "poll_or_question": f"What do you think about {topic}?",
        "interaction_prompt": "Tap to vote.",
        "supporting_text": topic,
        "cta": call_to_action(seed),
        "hashtags": " ".join(_hashtags(ctx)),
        "media_concept": "Image/video sequence with poll sticker.",
        "platform_notes": "Short, interactive, 24-hour lifespan.",
    }


def build_tiktok(ctx):
    topic = _topic(ctx)
    seed = topic + "|tiktok"
    hook = opening_style(seed, topic)
    return {
        "content_title": f"TikTok: {topic}",
        "main_content": f"{hook}\n\n{call_to_action(seed)}",
        "hook": hook,
        "script": f"0-3s: {hook}\n3-15s: Quick demo or tip.\n15-30s: Result + CTA.",
        "scene_suggestions": "Close-up, screen capture, talking head.",
        "on_screen_text": topic,
        "caption": f"{topic} {call_to_action(seed)}",
        "cta": call_to_action(seed),
        "hashtags": " ".join(_hashtags(ctx)),
        "media_concept": "Vertical video, fast cuts, trending audio optional.",
        "platform_notes": "Hook in first 3 seconds; conversational tone.",
    }


def build_youtube_shorts(ctx):
    topic = _topic(ctx)
    seed = topic + "|shorts"
    return {
        "content_title": f"Short: {topic}",
        "main_content": f"{opening_style(seed, topic)}\n\n{call_to_action(seed)}",
        "opening": opening_style(seed, topic),
        "script": f"Strong hook on {topic}, one tip, loop back to start.",
        "scene_structure": "Hook (3s) -> Tip (20s) -> Loop (2s).",
        "closing": call_to_action(seed),
        "caption": f"{topic} — short and useful.",
        "hashtags": " ".join(_hashtags(ctx)),
        "media_concept": "Vertical video <=60s, loop-friendly.",
        "platform_notes": "Single tip, loop-friendly structure.",
    }


def build_facebook(ctx):
    profile = ctx.get("brand_profile", {}) or {}
    idea = ctx.get("selected_idea", {}) or {}
    topic = _topic(ctx)
    seed = topic + "|facebook"
    voice = (profile.get("brand_voice") or "accessible").lower()
    opening = opening_style(seed, topic)
    if voice == "casual":
        opening = opening.replace("Here's why", "Hey —")
    body = (
        f"{opening}\n\n"
        f"{idea.get('notes') or topic}.\n\n"
        f"What this means for you: {content_angle(seed)}.\n\n"
        f"{call_to_action(seed)}"
    )
    tags = _hashtags(ctx)
    return {
        "content_title": f"Facebook: {topic}",
        "main_content": body,
        "hook": opening,
        "cta": call_to_action(seed),
        "hashtags": " ".join(tags),
        "media_concept": "Link preview + short summary image.",
        "platform_notes": "Accessible tone, community-focused.",
    }


def build_reddit(ctx):
    topic = _topic(ctx)
    seed = topic + "|reddit"
    return {
        "content_title": f"Reddit discussion: {topic}",
        "main_content": f"Opening observation on {topic}.\n\n{call_to_action(seed)}",
        "community_title": f"What's the community take on {topic}?",
        "discussion": f"Value-first explanation of {topic} without a hard sell.",
        "cta": call_to_action(seed),
        "hashtags": "",
        "media_concept": "Text post, optional screenshot.",
        "platform_notes": "No aggressive promotion; follow subreddit rules.",
    }


def build_pinterest(ctx):
    topic = _topic(ctx)
    seed = topic + "|pinterest"
    return {
        "content_title": f"Pin: {topic}",
        "main_content": f"Search-friendly description about {topic}.",
        "search_title": f"{topic} ideas and inspiration",
        "description": f"Discover how {topic} can help. Save for later.",
        "visual_concept": "Infographic or cheat-sheet pin.",
        "keywords": ", ".join([k.strip() for k in (_topic(ctx) + " ideas").split()][:5]),
        "hashtags": " ".join(_hashtags(ctx)),
        "media_concept": "Vertical infographic or cheat sheet.",
        "platform_notes": "Search-friendly, evergreen visual.",
    }


def build_threads(ctx):
    topic = _topic(ctx)
    seed = topic + "|threads"
    return {
        "content_title": f"Threads: {topic}",
        "main_content": f"{opening_style(seed, topic)}\n\n{call_to_action(seed)}",
        "observation": opening_style(seed, topic),
        "discussion_prompt": f"What's your experience with {topic}?",
        "supporting_statement": topic,
        "cta": call_to_action(seed),
        "hashtags": " ".join(_hashtags(ctx)),
        "media_concept": "Short text thread, optional image.",
        "platform_notes": "Concise, conversational, discussion-oriented.",
    }


PLATFORM_BUILDERS = {
    "LinkedIn": build_linkedin,
    "Instagram": build_instagram_reel,
    "Instagram Reel": build_instagram_reel,
    "Instagram Story": build_instagram_story,
    "TikTok": build_tiktok,
    "YouTube Shorts": build_youtube_shorts,
    "Facebook": build_facebook,
    "Reddit": build_reddit,
    "Pinterest": build_pinterest,
    "Threads": build_threads,
}


def build_platform_content(platform_name, ctx):
    builder = PLATFORM_BUILDERS.get(platform_name)
    if not builder:
        # Generic fallback
        topic = _topic(ctx)
        seed = topic + "|generic"
        body = f"{opening_style(seed, topic)}\n\n{call_to_action(seed)}"
        return {
            "content_title": f"{platform_name}: {topic}",
            "main_content": body,
            "hook": opening_style(seed, topic),
            "cta": call_to_action(seed),
            "hashtags": " ".join(_hashtags(ctx)),
            "media_concept": "Platform-specific asset.",
            "platform_notes": f"Generic builder for {platform_name}.",
        }
    return builder(ctx)
