import pytest
from farm import story_share
from test_mode_regressions_js import run_js


def test_share_does_not_straighten_a_swipe_or_allow_invalid_bends():
    args = dict(x1=0.1, y1=0.2, x2=0.6, y2=0.9, duration=.4, path=[[.31,.6]])
    step = {"kind": "swipe", "args": args}
    saved = story_share._encode_step(step)
    assert story_share._decode_step(saved) == step
    assert "по траектории" in story_share.preview(dict(format=story_share.FORMAT,version=1,
                                                       name="Свайп",steps=[saved]))["steps_text"][0]
    for path in (None, [], [[1,0]]*17, [[True,0.2]], [[1,2]]):
        with pytest.raises(story_share.ShareError):
            story_share._decode_step(dict(saved,path=path))


def test_operator_language_in_step_search():
    run_js(["addstep.js"],r"""
const presets=[{key:'screenshot',title:'Скриншот',desc:'Сохранить экран',steps:[],group:'system'},
               {key:'search_enter',title:'Найти по запросу',steps:[],group:'input'}];
const cards=addStepBuildCards({groups:[{items:[{key:'presets'}]}]},presets);
assert.equal(addStepSearch('Снимок экрана!',cards)[0].preset,'screenshot');
assert.equal(addStepSearch('найти товар',cards)[0].preset,'search_enter');
""")
