# T-349 paired vertex addressing study

Run stats.sh stats through the quick queue from the OoT work root. The pinned library is 802d58183c87. Recompile all partners with the same deployment target and Mac flags. Use T-326 vpair_stats with the real partner keys, game function constants and its test descriptor. This is compiler reflection, with no draws or dispatches. Keep hypothetical libraries out of gameplay.

* terrain pairs 9b1e86f3 with 1e4d2630.
* raw pairs b1f06157 with 5684f5e6. The guard variant uses the p6 gameplay source.
* sibling pairs e9d9c742 with 5684f5e6.

Storage bypasses sparse storage helpers and corresponding bounds guards for ordinary word loads. Direct replaces raw translation and cache handling with a single address delta. Bounded adds a single interval check. Both combines storage and direct. The onlyFSstorage controls change just the fragment stage. These diagnostic simplifications assume dense backing and valid inputs. Compiler resource differences do not establish safety or runtime performance. Shader pair identity matters because unused vertex outputs can disappear during pipeline compilation.
