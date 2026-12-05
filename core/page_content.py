PAGE_DEFINITIONS = {
    "home": {
        "label": "Homepage",
        "description": "Main welcome message and church story.",
        "fields": {
            "hero_kicker": ("Hero label", "Bethel Eritrean Church", "text"),
            "hero_line_1": ("Hero first line", "Rooted in Christ.", "text"),
            "hero_line_2": ("Hero second line", "Growing together.", "text"),
            "hero_intro": ("Hero introduction", "A faith that forms us. A family that holds us. A future we are building together.", "textarea"),
            "story_eyebrow": ("Story label", "A church that feels like home", "text"),
            "story_heading": ("Story heading", "Faith carried forward.\nCommunity built to last.", "textarea"),
            "story_body": ("Story paragraph", "Since 2001, Bethel has been an anchor for Eritrean families—a place where children know their heritage, young people find their calling, and newcomers find family. In mid-June 2026, we joyfully celebrated 25 years of God’s faithfulness.", "textarea"),
        },
    },
    "about": {
        "label": "About page",
        "description": "Church story, mission, values, and pastor biography.",
        "fields": {
            "hero_eyebrow": ("Hero label", "About Bethel", "text"),
            "hero_title": ("Hero heading", "A place of faith,\nhope & love.", "textarea"),
            "hero_intro": ("Hero introduction", "We are an Eritrean church family in Metro Atlanta seeking to love God, live by His Word, and welcome every generation into a life of faith.", "textarea"),
            "church_heading": ("Church story heading", "Building a community of faith.", "text"),
            "church_story": ("Church story", "Since 2001, Bethel has been a spiritual home where families worship, children learn biblical values, young people find encouragement, and generations grow together.\n\nIn mid-June 2026, our church family celebrated Bethel’s 25th anniversary—a joyful milestone honoring God’s faithfulness across generations.\n\nWe invite you to join us on the journey as we seek to live in a way that honors God and shares His hope with Metro Atlanta.", "textarea"),
            "mission": ("Mission statement", "To glorify God by making disciples who love Jesus, serve others, and share the hope of the Gospel with our community and the world.", "textarea"),
            "pastor_name": ("Pastor name", "Pastor Abraham Yosief", "text"),
            "pastor_title": ("Pastor title", "Senior Pastor", "text"),
            "pastor_intro": ("Pastor introduction", "Pastor Abraham has served in Christian ministry across Eritrea, Europe, and North America for more than five decades.", "textarea"),
            "pastor_biography": ("Pastor biography", "His ministry journey includes pastoral and regional leadership in Addis Ababa, evangelism and discipleship work throughout Eritrea and Ethiopia, pastoral service in Nairobi and London, and leadership among Eritrean evangelical church fellowships in Europe and North America.\n\nThrough seasons of sacrifice—including imprisonment for preaching the Gospel—he has remained steadfast in his calling. Today, he shepherds Bethel’s congregation with cross-cultural wisdom, a heart for discipleship, and a deep commitment to abundant life in Christ.", "textarea"),
        },
    },
    "visit": {
        "label": "Plan your visit",
        "description": "Visitor welcome, gathering introduction, and closing invitation.",
        "fields": {
            "hero_eyebrow": ("Hero label", "You are welcome here", "text"),
            "hero_title": ("Hero heading", "Come worship\nwith us.", "textarea"),
            "hero_intro": ("Hero introduction", "Whether you are new to faith, new to Atlanta, or looking for a church family, there is a place for you at Bethel.", "textarea"),
            "gathering_heading": ("Gathering heading", "There is a place for everyone.", "text"),
            "gathering_intro": ("Gathering introduction", "We gather throughout the week for worship, biblical learning, prayer, and fellowship.", "textarea"),
            "closing_heading": ("Closing heading", "Come and see.", "text"),
            "closing_body": ("Closing invitation", "You do not need to have everything figured out. Come as you are—we look forward to meeting you.", "textarea"),
        },
    },
    "ministries": {"label": "Ministries directory", "description": "Introduction above all ministries.", "fields": {"hero_eyebrow": ("Hero label", "Find your place", "text"), "hero_title": ("Hero heading", "Ministries for every generation.", "text"), "hero_intro": ("Hero introduction", "Discover ways to grow, serve, worship, and build lasting relationships at Bethel.", "textarea")}},
    "activities": {"label": "Activities & galleries", "description": "Introduction above public photo albums.", "fields": {"hero_eyebrow": ("Hero label", "Church life in pictures", "text"), "hero_title": ("Hero heading", "Moments we share together.", "text"), "hero_intro": ("Hero introduction", "Explore worship, fellowship, conferences, outdoor activities, and special moments from our church family.", "textarea")}},
    "events": {"label": "Events page", "description": "Introduction above upcoming public events.", "fields": {"hero_eyebrow": ("Hero label", "What’s happening", "text"), "hero_title": ("Hero heading", "Upcoming and noteworthy.", "text"), "hero_intro": ("Hero introduction", "Join us for worship, fellowship, learning, and special gatherings.", "textarea")}},
    "resources": {"label": "Resources page", "description": "Introduction above teachings and downloads.", "fields": {"hero_eyebrow": ("Hero label", "Learn and grow", "text"), "hero_title": ("Hero heading", "Resources for your faith journey.", "text"), "hero_intro": ("Hero introduction", "Explore teachings, statements of faith, ministry materials, and church resources.", "textarea")}},
    "archive": {"label": "Event archive", "description": "Introduction above past events and memories.", "fields": {"hero_eyebrow": ("Hero label", "Remember · Reflect · Give thanks", "text"), "hero_title": ("Hero heading", "Stories from our church life.", "text"), "hero_intro": ("Hero introduction", "Explore past gatherings, special events, ministry activities, and moments that shaped our community.", "textarea")}},
}


def page_defaults(slug):
    definition = PAGE_DEFINITIONS.get(slug, {})
    return {key: spec[1] for key, spec in definition.get("fields", {}).items()}
