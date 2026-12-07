"""All Discord entity IDs — roles, channels, and custom emoji.

Single source of truth for the literal snowflake IDs the bot references.
"""
roles = {
    "admins": [
        1427016174444613804, # the man behind the challenge
        1433828741548740781  # moderator
    ],
    "new_people": [
        1445189559200776302, # cat: activity
        1442132238660796416, # not available
        1445190367006818324, # cat: common
        1433872100837425193, # newbie
        1427076669264498820, # person
        1445134463263707156, # cat: badges
        1445191573305425930, # none
        1445191426920153159, # cat: misc
        1445191748010770493, # none
    ],
    "role_check": [
        1445189559200776302, # cat: activity
        1445190367006818324, # cat: common
        1445134463263707156, # cat: badges
        1445191426920153159, # cat: misc
    ],

    "bot": 1442086763161194597,
    "leader": 1426973394099896507,


    # "in_vc_leader": 1427076452477702191,
    # "in_vc_2_leader": 1444027828898238605,
    # "in_vc_3_leader": 1464748454193659967,

    "in_vc": 1427076261586669688,
    "in_vc_2": 1444027810594295908,
    "in_vc_3": 1464748438754295975,

    # "available_leader": 1434629548347232326,
    "available": 1434629510031999269,
    "available_not_in_vc": 1442132263071645779,
    "available_not_in_vc_2": 1444027740352155688,
    "available_not_in_vc_3": 1464748458698211338,
    "not_available": 1442132238660796416,


    "birthday": 1439339439762444552,
    "inactive": 1434659281822679232,
    "explained_inactive": 1444665652450169036,
    "person": 1427076669264498820,
    "newbie": 1433872100837425193,
    "warn_1": 1442596622013038704,
    "warn_2": 1442596750576717905,
    "warn_3": 1442623000452005948,
    "mod": 1433828741548740781,
    "spoiler": 1451675068114669740,
    "verifier": 1466886852039671962,
    "alts": 1427013313837011175,  # excluded from member counts

    "booster": 1429256434323034235,
    "booster_inactive": 1511745346852884582,
    "booster_explained_inactive": 1511745396630753280,
    "booster_newbie": 1511745775976321144,

    # leaderboard display badges (user-chosen)
    "lb_display_top_1": 1469749458777538776,
    "lb_display_top_2": 1469749287196950826,
    "lb_display_top_3": 1469749290116190459,
    "lb_display_not_top": 1469749283946500119,

    # leaderboard normal badges (auto-assigned)
    "lb_top_1": 1469749299943440447,
    "lb_top_2": 1469749302636056759,
    "lb_top_3": 1469749305697898750,

    # completion roles
    "completion_all_base": 1453450000297365576,
    "completion_all_ultimate": 1454594165857063004,
}


channels = {
    "vc": 1426972811293098015,
    "vc2": 1444027467290513448,
    "vc3": 1464741550482264064,
    "mod_vc": 1577361110473113780,
    "chat": 1426972811293098014,
    "availability": 1434653852367585300,
    "availability_message": 1434654321886363658,
    "availability_reaction": 1439620553572089900,
    "ps_link": 1426974154556702720,
    "best_runs": 1427066908812906526,
    "mod_chat": 1442499917728976917,
    "leader_chat": 1453699078977224876,
    "verifier_chat": 1503712197623156746,
    "logs_channel": 1453370470584815697,
    "spoiler": 1451673464359358465,
    "spoiler_access": 1451675640771383478,
    "spoiler_role": 1451675068114669740,
    "leaderboard": 1456353494448734331,
    "challenge_log_thread": 1457200972215484417,
    "suggestions": 1448500884664225866,
    "deleted_vault": 1550918177716961320,
    "announcements": 1434248797369663518,

    "challenge_rules": 1455010906818871459,
    "challenge_rules_updates": 1575295998467514429
}


emoji = {
    "join": "<:join:1436503008924926052>",
    "leave": "<:leave:1436503027937841173>",
    "ban": "<:ban:1438882547588141118>",
    "kick": "<:kick:1439803052826689537>",
    "app_join": "<:newapp:1438882548829913209>",
    "app_leave": "<:removedapp:1438882550075621538>",

    "available": "<:available:1436525036281532449>",
    "unavailable": "<:notavailable:1436528517956374578>",

    "edit": "<:edit:1444529076516688064>",

    "join_vc": "<:join_vc:1436503046107566181>",
    "leave_vc": "<:leave_vc:1436528566174220289>",
    "edit_g": "<:edit_g:1464760651120509072>",

    "join_vc_2": "<:join_vc_2:1444102928880242709>",
    "leave_vc_2": "<:leave_vc_2:1444327229210497237>",
    "edit_p": "<:edit_p:1464760669596553246>",

    "join_vc_3": "<:join_vc_3:1464759555199078474>",
    "edit_r": "<:edit_r:1464760671031005396>",

    "join_vc_mod": "<:join_vc_mod:1578754545025155134>",
    "edit_y": "<:edit_y:1578754543464742923>",

    "stage_join": "<:join_stage:1506528797652947036>",
    "stage_leave": "<:leave_stage:1506528799003512953>",
    "stage_speaker": "<:stage_speaker:1506528796545908856>",
    "stage_listener": "<:stage_listener:1506528795438616726>",

    "leader_promotion": "<:leader_promotion:1442087863347974294>",
    "leader_demotion": "<:leader_demotion:1442087886391607376>",
    "mod_promotion": "<:mod_promotion:1578754960399667392>",
    "mod_demotion": "<:mod_demotion:1578754997670121663>",
    "verifier_promotion": "<:verifier_promotion:1578754568571986012>",
    "verifier_demotion": "<:verifier_demotion:1578754916543897702>",

    "leader": "<:leader:1578754541015539823>",
    "mod": "<:mod:1578754546971447296>",
    "verifier": "<:verifier:1578754538939089037>",

    "birthday": "",
    "death": "<:death:1436531054704852993>",
    "disconnect": "<:disconnected:1439792812165038080>",
    "blank": "<:blank:1436531505831612456>",
    "newbie": "🎉",
    "inactive": "🛌",
    "inactive_revoke": "🏆",
    "explained_inactive": "✅",

    "knife": "🔪",
    "hug": "🫂",
    "kiss": "💋",
    "high_five": "✋",
    "handshake": "🤝",
    "fire": "🔥",
    "punch": "👊",
    "slap": "👋",
    "pat": "🫳",
    "touch": "👉",

    "lb_top_1": "<:leaderboard_top_1:1469760932950573117>",
    "lb_top_2": "<:leaderboard_top_2:1470181634111443217>",
    "lb_top_3": "<:leaderboard_top_3:1470181674804580422>",

    "star_completion": "<:star_completion:1453452694592159925>",
    "star_pure_completion": "<:star_pure_completion:1453452636618752214>",

    '0': '<:0_:1444462399632445473>',
    '1': '<:1_:1444462401075548353>',
    '2': '<:2_:1444462402312736962>',
    '3': '<:3_:1444462403902505134>',
    '4': '<:4_:1444462405286629618>',
    '5': '<:5_:1444462406779801734>',
    '6': '<:6_:1444462407962329088>',
    '7': '<:7_:1444462409342255204>',
    '8': '<:8_:1444462410584035388>',
    '9': '<:9_:1444462412559290492>',

    '0b': '<:0b:1448879492884861040>',
    '0g': '<:0g:1448879494063587509>',
    '0p': '<:0p:1448879495393054891>',
    '0r': '<:0r:1464759439784411166>',
    '0y': '',

    '1b': '<:1b:1448879496374779945>',
    '1g': '<:1g:1448879497838334122>',
    '1p': '<:1p:1448879499184705679>',
    '1r': '<:1r:1464759440795369472>',
    '1y': '',

    '2b': '<:2b:1448879500711690512>',
    '2g': '<:2g:1448879502422835452>',
    '2p': '<:2p:1448879504490762390>',
    '2r': '<:2r:1464759441911185469>',
    '2y': '',

    '3b': '<:3b:1448879506612813926>',
    '3g': '<:3g:1448879507753668638>',
    '3p': '<:3p:1448879508827672656>',
    '3r': '<:3r:1464759444322652443>',
    '3y': '',

    '4b': '<:4b:1448879509934964942>',
    '4g': '<:4g:1448879511205707796>',
    '4p': '<:4p:1448879512350887996>',
    '4r': '<:4r:1464759445442789579>',
    '4y': '',

    '5b': '<:5b:1448879513755979848>',
    '5g': '<:5g:1448879515206942771>',
    '5p': '<:5p:1448879516561702913>',
    '5r': '<:5r:1464759447422369803>',
    '5y': '',

    '6b': '<:6b:1448879517950017616>',
    '6g': '<:6g:1448879519942316132>',
    '6p': '<:6p:1448879521708376237>',
    '6r': '<:6r:1464759448584327339>',
    '6y': '',

    '7b': '<:7b:1448879523016872042>',
    '7g': '<:7g:1448879524350787775>',
    '7p': '<:7p:1448879526485426336>',
    '7r': '<:7r:1464759449666322493>',
    '7y': '',

    '8b': '<:8b:1448879527634931843>',
    '8g': '<:8g:1448879528825847951>',
    '8p': '<:8p:1448879529878618213>',
    '8r': '<:8r:1464759450765230133>',
    '8y': '',

    '9b': '<:9b:1448879531162210413>',
    '9g': '<:9g:1448879532508451019>',
    '9p': '<:9p:1448879535033421935>',
    '9r': '<:9r:1464759452316991619>',
    '9y': ''
}


# ── Single user IDs ──────────────────────────────────────────────────────────

OWNER_ID = 534097411048603648  # lostya


# ── Reaction roles ───────────────────────────────────────────────────────────
# message_id -> { emoji: role_id }
REACTION_ROLES = {
    1451676590558937221: {
        '⚠️': 1451675068114669740,  # == roles['spoiler']
    },
}


# ── Forum auto-tagging ───────────────────────────────────────────────────────
# forum_channel_id -> tag_id applied to every new thread in that forum
FORUM_CHANNEL_TAG_IDS = {
    1443764605695557753: 1456989366076313773,
    1465308641757364397: 1467173431605985331,
}


# ── Module-level channel/message IDs ────────────────────────────────────────
# Previously hardcoded inside modules/{verification,role_management,badges,
# activity}.py — moved here so the staging-IDs swap covers them too.

VERIFICATION_FORUM_ID = 1502768684085678200
RELATIONS_CHANNEL_ID = 1503134832719302866
WARDROBE_CHANNEL_ID = 1468068634680229979

INTERESTED_MESSAGE_BASE = 1464609114612302035
INTERESTED_MESSAGE_STAR = 1467834855315210376
INTERESTED_MESSAGE_ULTIMATE = 1467834856640745542
