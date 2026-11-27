@character hoshiko "Hoshiko" default_expression="smile" color="#7dd3fc"
@default player_name = "Alex"

## Studio Bumper --- prologue
~ video studio_intro skippable=true
~ fade_in duration=0.6
~ bg classroom_day with wipe_left duration=0.8
~ crossfade_bgm theme_afternoon duration=1.0
~ show hoshiko smile at center with fade duration=0.5
Narrator: The late-afternoon sun warms the empty classroom as you pack your bag.
@input player_name "What should Hoshiko call you?" default="Alex" max_length=16
Hoshiko (smile): Oh, hey [player_name]! I'm glad I caught you before you left.
Hoshiko (surprised): Wait... {cps=12}did you forget what today is?{/cps} Haha, just teasing!
~ camera pan x=140 y=-40 zoom=1.35 duration=0.8 easing=ease_out_quad
Hoshiko (embarrassed): Look at that sky outside. Let's not waste a single minute of it.
~ camera reset duration=0.6
? Catch the coastal train before sunset (train_route) [timeout=5.0 default=1]
? Walk down the lantern-lit shopping street (street_route)

## Coastal Sunset --- train_route
~ bg train_evening with iris duration=0.9
~ crossfade_bgm theme_sunset duration=1.2
~ show hoshiko smile at center_left with fade duration=0.4
~ unlock cg cg_sunset_train
~ achievement ach_golden_hour
Narrator: The coastal train glides along the cliffs, bathed in amber and violet light.
Hoshiko (smile): Thanks for rushing to the station with me, [player_name].
- Moments like this feel like they belong in a movie.
> finale

## Evening Arcade --- street_route
~ bg street_evening with crossfade duration=0.9
~ crossfade_bgm theme_twilight duration=1.2
~ show hoshiko smile at center with fade duration=0.4
~ unlock cg cg_evening_stroll
~ achievement ach_lantern_walk
Narrator: Warm shopfront lanterns flicker to life along the quiet evening street.
~ roll_check luck dc=10 into=lucky_draw
@if lucky_draw and "student_id" in inventory
    Hoshiko (smile): Ooh, you've got [club_points] club points saved up! Let's try the crane game, [player_name]!
@else
    Hoshiko (smile): No rush at all, [player_name]. Let's check out the arcade on the corner!
@end
~ arcade_challenge crane_game level=2 into=prize_won
@if prize_won == "plushie"
    Hoshiko (surprised): No way, you actually won the starlight plushie?!
@else
    Hoshiko (smile): Good try! Maybe we can stop by the bakery before it closes!
@end
> finale

## Tomorrow's Promise --- finale
~ bg busstop_day with crossfade duration=0.8
~ camera pan x=0 y=-20 zoom=1.15 duration=0.7
~ achievement ach_demo_complete
Hoshiko (smile): Same time tomorrow, [player_name]?
Narrator: {cps=16}Until the next bell rings.{/cps}
~ camera reset duration=0.4
