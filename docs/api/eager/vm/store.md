# eager.vm.store

Inverse-delta variable store backing `StoryVM` variables: `StoreDict` plus the `RevertableList` / `RevertableDict` / `RevertableSet` containers, which log inverse operations so rollback can revert mutations.

::: eager.vm.store
