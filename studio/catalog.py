"""Original editorial recipes. Parameters are implemented by the baseline renderer."""
from dataclasses import dataclass, asdict
@dataclass(frozen=True)
class Style:
    id: str
    name: str
    family: str
    pace: float
    grade: str
    layout: str
    accent: str
    direction: str
    hook: str

# Pace is suggested clip length in seconds; layout is fill or fit.
ROWS = [
("cinematic-launch","Cinematic Launch","Brand",3.5,"cinematic","fill","46D6D3","Reveal the product with deliberate compositions, contrast, then a clear benefit.","Open on the strongest reveal."),
("saas-demo","SaaS Product Demo","Technology",4,"clean","fit","7AB6FF","Use actual product footage, feature labels and a proof screen; avoid fictitious UI.","Show the result before the workflow."),
("developer-build","Developer Build Log","Technology",3,"cool","fit","62E4B9","Alternate terminal, UI and outcome; redact secrets and enlarge relevant code.","Show the finished feature first."),
("app-walkthrough","App Walkthrough","Technology",4,"clean","fit","8FB9FF","Keep controls legible, focus on one interaction per beat.","State the problem solved."),
("ai-workflow","AI Workflow Reveal","Technology",3,"cool","fit","AA91FF","Show input, visible processing, verified output; no fabricated agent events.","Show the before/after."),
("feature-drop","Feature Drop","Technology",2.5,"vivid","fit","F2C76A","Start with feature name, demonstrate it with actual evidence, finish with availability.","Lead with the new capability."),
("minimal-product","Minimal Product","Brand",4,"clean","fill","D8DCE6","Use negative space, one message per shot and restrained movement.","Use a bold product close-up."),
("premium-luxury","Premium Luxury","Brand",5,"cinematic","fill","C7A97A","Slow detail shots, tactile textures, restrained captions.","Show texture or craftsmanship."),
("product-unboxing","Product Unboxing","Commerce",3,"warm","fill","F0B46D","Sequence packaging, reveal, detail and practical use; preserve real reactions.","Tease the reveal."),
("ugc-review","UGC Review","Commerce",3.5,"warm","fill","F7C86C","Keep authentic voice, imperfections and evidence; disclose sponsorship.","Lead with the honest verdict."),
("before-after","Before / After","Commerce",3,"clean","fill","6DE0B4","Match framings, label both states, disclose material changes.","Show the contrast quickly."),
("testimonial","Customer Testimonial","Commerce",5,"warm","fill","F1D19A","Preserve consent and meaning; use a concrete result, not invented claims.","Start with a complete strong quote."),
("offer-explainer","Offer Explainer","Commerce",3,"vivid","fill","FFC85F","Show actual offer, qualification and CTA; verify all prices/dates.","Open with a clear offer."),
("talking-head","Talking Head","Creator",4,"clean","fill","F4E27D","Keep natural breathing and sentence integrity; cut only genuine dead air.","Use a strong spoken sentence."),
("podcast-highlights","Podcast Highlights","Creator",5,"warm","fill","FFC18F","Keep speaker context and coherent sentences; use alternate angle if supplied.","Open with a self-contained insight."),
("podcast-intro","Podcast Intro","Creator",2.5,"cinematic","fill","FF967D","Build a brief thematic teaser from real excerpts; do not misquote.","Start with the most compelling line."),
("storytime","Storytime","Creator",4,"warm","fill","F9C77C","Build setup, turn and payoff using the actual story.","Introduce the unanswered question."),
("day-in-life","Day in the Life","Creator",3,"warm","fill","FFCF8C","Chronological montage with time/location only if verified.","Open with a memorable moment."),
("vlog-montage","Vlog Montage","Creator",2.5,"vivid","fill","E5ADFF","Alternate detail and wide shots; preserve original ambient audio.","Lead with a visually strong moment."),
("behind-scenes","Behind the Scenes","Creator",3.5,"clean","fill","80D4FF","Show authentic preparation, process and result; avoid staging claims.","Reveal what viewers usually miss."),
("educational-explainer","Educational Explainer","Education",4,"clean","fit","6DDBD1","Use one concept per beat and verified examples; make labels legible.","Ask the learning question."),
("micro-lesson","Micro Lesson","Education",3.5,"clean","fit","FFE07B","Teach one skill with an example and short recap.","Lead with a concrete mistake or tip."),
("language-lesson","Language Lesson","Education",4,"warm","fit","F4D581","Show accurate word, meaning, example and accessible captions.","Begin with the target phrase."),
("faq","FAQ Answer","Education",4,"clean","fill","80CFFF","Show the question, give concise answer and evidence.","Display the real question."),
("myth-vs-fact","Myth vs Fact","Education",3,"clean","fit","7AE1B6","Distinguish evidence from speculation; do not invent statistics.","Start with a common misconception."),
("tutorial-steps","Step-by-step Tutorial","Education",5,"clean","fit","9ADFFF","Number verifiable steps and show each action.","Present the final result."),
("comparison","Side-by-side Analysis","Education",4,"clean","fit","B7A4FF","Use consistent comparison criteria; supplied clips can be sequenced in baseline.","Open with the comparison question."),
("kinetic-type","Kinetic Typography","Motion",2,"vivid","fill","F7D86A","Animate only meaningful words, preserve legibility and safe margins.","Start with one powerful phrase."),
("editorial-magazine","Editorial Magazine","Motion",4,"warm","fit","F2CBA6","Use grid-led compositions, short headlines and tactile imagery.","Start on the strongest image."),
("paper-collage","Paper Collage","Motion",3,"warm","fit","E6C585","Use original or licensed cutouts, layer depth and tactile transitions.","Open with an unexpected collage."),
("poster-motion","Poster Motion","Motion",2.5,"vivid","fit","FF9B83","One image and one strong line per beat, oversized type within safe area.","Lead with the poster headline."),
("glass-interface","Glass Interface","Motion",3.5,"cool","fit","94D9FF","Use restrained translucent shapes and high contrast text.","Show the main object against clean depth."),
("pixel-retro","Pixel Retro","Motion",2.5,"vivid","fit","A4F58D","Use original pixel-inspired graphics and simple color blocks.","Open with a bold pixel title."),
("comic-panels","Comic Panels","Motion",3,"vivid","fit","FFC76F","Use original illustrated panels and readable speech bubbles.","Start with a clear panel reveal."),
("diagram-motion","Diagram Motion","Motion",4,"clean","fit","6BE2D2","Explain relationships with arrows and labels; avoid false data.","Show the system overview."),
("logo-reveal","Logo Reveal","Motion",2.8,"cinematic","fit","65E5D5","Use user-provided logo and simple scale or opacity animation.","Start with an abstract brand cue."),
("documentary","Mini Documentary","Film",5.5,"cinematic","fill","E7CDA6","Build a factual arc, preserve quotes and contextualize footage.","Start with a real moment of tension."),
("travel-story","Travel Story","Film",3.5,"warm","fill","FFC08E","Use a place-based arc with real landmarks and natural ambience.","Open with the strongest location shot."),
("sports-highlight","Sports Highlight","Film",2,"vivid","fill","E8F17C","Favor authentic action and clear chronological context.","Open with an exciting action shot."),
("fitness-technique","Fitness Technique","Film",4,"clean","fill","83E3BD","Show whole safe movement and neutral cues, avoid unsupported health claims.","Lead with the movement demonstrated."),
("food-process","Food Process","Lifestyle",3,"warm","fill","FFB775","Sequence ingredients, actions and finished dish.","Show the finished food."),
("recipe-quick","Quick Recipe","Lifestyle",3,"warm","fill","F5D278","Keep ingredients and measurements correct; use supplied footage.","Lead with the finished result."),
("fashion-lookbook","Fashion Lookbook","Lifestyle",3.5,"clean","fill","DDBBFF","Sequence full outfit and detail; preserve natural colors.","Open with the signature look."),
("architecture-tour","Architecture Tour","Lifestyle",5,"clean","fit","C9DDF0","Move from exterior to interior; use wide compositions.","Begin with a striking feature."),
("event-recap","Event Recap","Lifestyle",2.8,"vivid","fill","FFD17C","Show setting, key moments and participants with permission.","Start with a strong event moment."),
("community-recap","Community Recap","Lifestyle",3.5,"warm","fill","FFD1A0","Show authentic people and participation, no invented metrics.","Open with real community energy."),
("lofi-authentic","Lo-fi Authentic","Social",4,"warm","fill","F6DFA8","Keep casual framing and original voice, avoid overprocessing.","Use a natural opening moment."),
("fast-cut-reel","Fast Cut Reel","Social",1.8,"vivid","fill","C1F477","Short visual beats, legible captions, no gratuitous flashes.","Start with a compelling visual action."),
("loop-reel","Loop Reel","Social",3,"clean","fill","8ADCEE","Plan matching first/last visuals and sound; verify seamlessness manually.","Open on the end-linked motif."),
("reaction-commentary","Reaction Commentary","Social",4,"clean","fill","F8C68B","Use authorized footage and clearly distinguish commentary; do not fake reactions.","Lead with the actual reaction."),
("news-brief","News Brief","Social",4,"clean","fit","9DC6FF","Timestamp sources and distinguish fact from speculation.","Lead with the documented news."),
("challenge-recap","Challenge Recap","Social",3,"vivid","fill","E4E77A","Show real challenge rules, attempts and outcome; no risky stunts.","Open with the stakes."),
("case-study","Case Study","Business",5,"clean","fit","80DBB1","Use verified metrics, baseline, intervention and result.","Lead with a supported outcome."),
("founder-story","Founder Story","Business",4,"warm","fill","F2BB83","Keep first-person context, motivations and real milestones.","Open with the turning point."),
("recruitment","Recruitment Reel","Business",4,"clean","fill","8FB8FF","Describe actual role, team and application process.","Open with what the role does."),
("course-promo","Course Promo","Business",3.5,"vivid","fill","FFCE7F","Show genuine classes and learning outcomes; verify dates and offers.","Lead with the learner's goal."),
("office-tour","Office Tour","Business",4,"clean","fill","83D9E6","Sequence real spaces without showing private information.","Start with the most useful space."),
("announcement","Announcement","Business",3,"clean","fit","7BE9D3","Include verified what, when, where and next step.","State the news immediately."),
]
STYLES={r[0]:Style(*r) for r in ROWS}
def list_styles(): return [asdict(s) for s in STYLES.values()]
