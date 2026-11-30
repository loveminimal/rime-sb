-- Created by Jack Liu <https://aituyaa.com>
--
-- 主键区符号映射，如：;q -> @、;w -> !
-- 使用 ; 作引导符，输入一个主键后立即上屏
-- ---------------------------------
-- 快符映射放在了 patch.yaml 的 在 quick_symbol/mapping 下，便于同步修改
-- 初始化符号输入的状态
local function init(env)
    local config = env.engine.schema.config
    env.quick_symbol_pattern = config:get_string("recognizer/patterns/quick_symbol") or "^;.$"
    env.quick_symbol_mapping = config:get_map("quick_symbol/mapping")
end

local function get_key_char(key_event)
    if key_event:release() or key_event:ctrl() or key_event:alt() or key_event:super() then
        return nil
    end
    if key_event.keycode < 0x20 or key_event.keycode > 0x7e then
        return nil
    end
    return string.char(key_event.keycode):lower()
end

local function processor(key_event, env)
    local engine = env.engine
    local context = engine.context
    local input = context.input

    -- 处理器运行在 speller 之前，需把当前按键补到已有输入后再匹配
    if input == ";" then
        local char = get_key_char(key_event)
        local pending_input = char and (input .. char) or input
        local value = char and env.quick_symbol_mapping and env.quick_symbol_mapping:get_value(char)
        local symbol = pending_input:match(env.quick_symbol_pattern) and value and value:get_string()
        if symbol then
            engine:commit_text(symbol)
            context:clear()
            return 1
        end
    end
    return 2
end

-- 导出到 RIME
return {
    init = init,
    func = processor
}
