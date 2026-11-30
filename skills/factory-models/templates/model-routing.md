# Model routing. One line per role. Every agent loads this file.
# Caps (owner, <date>): effort never above <level>. Model never above <model> without the owner's approval by name.
# Name model and effort on every subagent and run. Omitting the model inherits the parent's.

read-only search, inventories: <smallest model>
builds, bug fixes, test loops: <mid model> high, or a <other vendor> run at high
reviews of a <vendor A> build: <vendor B> high
specs, judgment, owner updates: <top model> high
contested design rulings: <top model> high, only on request
