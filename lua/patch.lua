--[[ 
这里追加一些 Lua 工具脚本
-- by Jack Liu <https://aituyaa.com>

其中：
- p_ 前缀表示 processors  → lua_processor@*p_func
- s_ 前缀表示 segmentors  → affix_segmentor
- t_ 前缀表示 translators → lua_translator@*t_func
- f_ 前缀表示 filters     → lua_filter@*f_func
--]] --
local rime = require "lib"
-- local logger = require "logger"	-- 💡注意开发测试完毕后要关闭，否则配置在移动端会出问题
-- local code_table = require "code_table"

-- 用于声笔飞虎中首字母大写转小写（纯习惯）
-- local function p_lower_first_char(key_event, env)
--     local context = env.engine.context
--     local input_text = context.input
--     if input_text:match('^%u') then
--         local lower_input = input_text:sub(1,1):lower() .. input_text:sub(2)
--         context.input = lower_input
--     end
--     return 2
-- end

-- 在过滤链末端注入日期候选，避免被其他翻译器的候选排序压后
local function f_date(input, env)
    local context = env.engine.context
    if context.input == "oii" then
        local segment = context.composition:back()
        if segment then
            local datetimes = {
                { text = os.date("%Y-%m-%d"), comment = "" },
                { text = os.date("%Y-%m-%d %H:%M"), comment = "2" },
                { text = os.date("`> %Y-%m-%d %H:%M`"), comment = "3" },
                { text = os.date("%H:%M"), comment = "7" },
            }
            for _, entry in ipairs(datetimes) do
                rime.yield(rime.Candidate("datetime", segment.start, segment._end, entry.text, entry.comment))
            end
        end
    end

    for candidate in input:iter() do
        rime.yield(candidate)
    end
end

-- 在候选菜单更新完成后处理 u ' 引导的唯一候选，避免在 filter 内重入翻译链
local p_auto_select = {}

function p_auto_select.init(env)
    local sbzdy_pattern = env.engine.schema.config:get_string("recognizer/patterns/sbzdy") or "^[u'][bpmfdtnlgkhjqxzcsrywv][a-z]*$"

    env.auto_selecting = false
    env.auto_select_connection = env.engine.context.update_notifier:connect(function(context)
        if env.auto_selecting
            or not context.input:find(sbzdy_pattern)
            or not context:has_menu() then
            return
        end

        local segment = context.composition:back()
        if not segment or not segment:has_tag("sbzdy") then
            return
        end

        env.auto_selecting = true
        local candidate_count = segment.menu:prepare(2)
        local candidate = candidate_count == 1 and segment:get_candidate_at(0)
        if candidate then
            context:select(0)
            context:commit()
        end
        env.auto_selecting = false
    end)
end

function p_auto_select.func()
    return rime.process_results.kNoop
end

function p_auto_select.fini(env)
    if env.auto_select_connection then
        env.auto_select_connection:disconnect()
        env.auto_select_connection = nil
    end
end

-- 注释那些事儿
local function f_comment(input, env)
    local context = env.engine.context
    local input_code = context.input
    local filtered_numeric_comment = false
    local visible_count = 0
    -- 🔅 ⚡️ 🍀 🕸️
    local first_candidate_spacer = '  ⚡️' -- string.rep(utf8.char(0x3000), 3)
    local select_keys = env.engine.schema.config:get_string('menu/alternative_select_keys') or ''
    if select_keys == '' then select_keys = env.engine.schema.select_keys or '' end

    for cand in input:iter() do
        local comment = cand.comment or ''

        -- 移除临时飞码长词编码补全中的 ~ 符号
        if comment:sub(1, 1) == '~' then
            comment = comment:sub(2)
        end

        -- 修改自造用户词提示图标
        if cand.type == 'completion' and comment:find('☯') then
            -- cand:get_genuine().comment = '🦄' -- 
            comment = comment:gsub('☯', '🦄')
        end

        -- local mark = ''
        -- ¹标识非 8105 通规字
        -- mark = code_table.index[cand.text] and '⁸' or ''
        -- cand:get_genuine().comment = mark .. cand.comment
        -- ²标识声笔字
        -- mark = (#input_code == 2 and code_table.sb[cand.text]) and 'ᵇ ' or ''
        -- cand:get_genuine().comment = mark .. cand.comment
        -- ³标识声偏字
        -- mark = (#input_code == 2 and code_table.sp[cand.text]) and 'ᵖ ' or ''
        -- cand:get_genuine().comment = mark .. cand.comment
        -- ⁴标识多音字
        -- local m_pinyin = code_table.multi[cand.text] and (' ' ..  code_table.multi[cand.text]) or ''
        -- mark = (code_table.multi[cand.text]) and 'ᵐ ' or ''
        -- cand:get_genuine().comment = mark .. cand.comment .. m_pinyin
        
        -- 过滤掉首字符为数字的注释选项（为了避免候选部分数字与aeuio掺杂）
        if comment == '' or not string.find('1234567890', comment:sub(1, 1), 1, true) then
            if filtered_numeric_comment and comment == '' and select_keys ~= '' then
                -- 只给过滤后前移的后续页首项补选键；保留 a/e/u/i/o 等原有注释。
                local pos = visible_count % select_keys:len() + 1
                local key = select_keys:sub(pos, pos)
                if key ~= '_' then
                    comment = key
                end
            end

            -- 首选项注释空白时，加入占位符，曲线实现增加其宽度
            if visible_count == 0 and comment == '' then
                comment = first_candidate_spacer
            end

            cand:get_genuine().comment = comment
            yield(cand)
            visible_count = visible_count + 1
        else
            filtered_numeric_comment = true
        end
    end
end

-- 除首选外不显示词
local function f_filter_non_first_word(input, env)
    -- local is_sbxd = env.engine.schema.schema_id == 'sbxd'
    local context = env.engine.context
	local is_show_word = context:get_option("is_show_word") or false    
    local count = 0
    local first_char = context.input:sub(1, 1)
    
    for cand in input:iter() do
        count = count + 1
        
        -- if is_show_word then
        if is_show_word or string.find('aeuio', first_char) then
            yield(cand)
        else
            if count == 1 then
                yield(cand)
            else
                if (utf8.len(cand.text) == 1) then
                    yield(cand)
                end
            end
        end    
    end    
end

-- 暴力 GC（上游已经修复 https://github.com/hchunhui/librime-lua/pull/308），该函数可废弃
-- 详情 https://github.com/hchunhui/librime-lua/issues/307
-- collectgarbage()：默认调用，等同于 collectgarbage("collect")，触发完整的垃圾回收。
-- collectgarbage("step")：执行垃圾回收的一小步。这个函数会返回一个布尔值，表示这一步是否完成了整个收集周期。
-- 这样也不会导致卡顿，那就每次都调用一下吧，内存稳稳的
local function t_force_gc()
    -- collectgarbage()
    collectgarbage("step")
end


return {
    -- p_lower_first_char = p_lower_first_char,
    -- t_force_gc = t_force_gc,
    f_date = f_date,
    p_auto_select = p_auto_select,
    f_comment = f_comment,
    -- f_filter_non_first_word = f_filter_non_first_word,
}
