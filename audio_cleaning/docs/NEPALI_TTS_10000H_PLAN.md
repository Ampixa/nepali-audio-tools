# Nepali TTS 10,000-Hour Program

Baseline date: 2026-07-15.

## Objective

Build a private, reproducible Nepali speech master with at least 10,000 hours
of deduplicated, final-accepted clean TTS audio. Every counted segment must be
queryable on provenance, retrieval, transcript, resolved audio, speaker,
quality, rights, and pipeline revision.

Historical directories containing `3000h` remain pinned inputs. They are not
the current completion target and must not be overwritten.

## Acceptance scorecard

| Measure | Target | Verified baseline |
| --- | ---: | ---: |
| final-accepted clean TTS hours | >=10,000 | 0 |
| speakers with >=10 accepted hours | >=60 | 0 |
| speakers with >=20 accepted hours | >=25 | 0 |
| speakers with >=50 accepted hours | >=15 | 0 |
| female speakers with >=10 accepted hours | >=20 | 0 |
| female speakers with >=20 accepted hours | >=10 | 0 |
| female speakers with >=50 accepted hours | >=5 | 0 |
| duplicate accepted IDs | 0 | 0 |
| known exact duplicate accepted audio | 0 | 0 |
| unresolved accepted audio references | 0 | 0 |
| orphan accepted audio objects | 0 | 0 |
| required contract coverage | 100% | 0% |

The frozen v6 contains 791,762 rows and 1,773.804584 hours. Its 1,244.0143
machine-gated TTS hours are opportunity, not final acceptance. The v6 and v5
rollback artifacts remain immutable.

## Execution hosts

- `omac` is the primary worker and staging host. It has 64 GiB RAM and about
  3.5 TiB free as of the baseline preflight. Capacity must be checked again
  before every substantial job.
- The local 18 GiB Mac is orchestration-only. Never run bulk audio work, model
  inference, alignment, training, MPS jobs, or large Parquet rewrites there.
- `host_execution_policy_v1.json` is the machine-readable placement contract.
  Heavy Python entry points require an explicit device and reject hosts below
  32 GiB RAM without an override. Root `AGENTS.md`, `GOAL.md`, and `PIPELINE.md`
  carry the same restriction for future agent and operator sessions.
- `k2` is a source and fallback host. Its active workloads must not be disturbed.
  Transfers must use low priority, bounded concurrency, and resumable files;
  no new direct k2 job may bypass the active serialized transfer controller.
- Protected Hugging Face credentials stay on authorized hosts. Public data can
  be retrieved on `omac` from pinned revisions without copying credentials.

Primary `omac` workspace:

```text
~/nepali_tts_10000h/
```

The workspace contains `inputs`, `manifests`, `jobs`, `logs`, `checkpoints`,
`quality`, `transcripts`, `speakers`, `dedupe`, `review`,
`publisher_candidates`, `failed_or_quarantined`, and `k2_mirror`.

## Pinned baseline

| Artifact | SHA-256 |
| --- | --- |
| frozen v6 segments | `e6898ee511c77066a840d4d0e48842d89c53083b8a908e1480792fa6757e434c` |
| frozen v6 speakers | `9701e7e6cc2e2a465ace338cc58172ba59d1059b4b6ed1b3083078cf3d0a190f` |
| source policy v1 | `7dd51a5db45068718fae014625ce61f84baee66fb21b9d2620971204a559bd41` |
| source policy v2 | `3cb74d61fa647b0e6492460756878a58b3180379a53735301c2e90e269d5fc1a` |
| repository agent host-safety contract | `c9648b562a669beb42b7cc5d6e4210b0dfbbabfcdd74cb198732e741f3e35656` |
| queryable corpus goal with remote-only compute placement | `6656960a7163195f1636efdd4593baed078648e3c23385c242057697780c0e48` |
| queryable pipeline with explicit remote device selection | `e3e4c357b51697051c35ed01c89d08023522e0b77b0bac98ae9a02603ba1689c` |
| host execution policy v1 | `f740d934d5411b227892d0f2c6ff5331038e8ed3e0025b8436cf91a6a9b56119` |
| fail-closed heavy-worker memory guard | `488b7ba4553cfbe0389d5740bf853464338d97e70fcbd1b1e8aea6ad8081c88e` |
| host execution policy auditor v1 | `08e98faa5055fcb265834adb41863306f7cdd4658c2a5f4261033dee6808b4a4` |
| guarded AST segment-enrichment entry point | `126152d04a473a04ed2a6b219389be865f17b1cdc5ce819ea5cd7ca08e3f8c18` |
| guarded chirp2 ECAPA entry point | `d005b8370fb8fdd6acfed9f417d55c03b3cfc656d98aae72aa7927a0d9705dc3` |
| guarded anchored-crawl ECAPA entry point | `d41cd31ddc876f4a8274dcbefc35126d9d75b1b5ba0ebc48d84eb18f9ad0829d` |
| guarded full-audio pyannote entry point | `906fe2cb92ecf49497ea6f465c21732111c10fd65ecfe8681cdbc2e029451ddb` |
| guarded cleaned-audio pyannote entry point | `4b623a2c31d70902a9f00f5eba0b1414e883b2a6a80d9a3df684438f81806091` |
| guarded direct MPS emotion runner | `dcc2b7da19820b1c3c196e26512aacc3df9cbcb23fcd3a15cd67324a747c23ed` |
| active source policy v7 | `d995590cc2c1c8f675a074927d8a3471f1ec3b8cf54a6be9fd6a6e505dd4822b` |
| historical source policy v6 | `e3f875f76463ddc2a8b96847c8a1582dbd37cba410473d041c4711083479a77f` |
| historical source policy v5 | `dd718ada83ba14cbcc1ea7643c1522c9d1ae1521387708d9cd155f1fb2e628c6` |
| historical source policy v4 | `3d02c74c88cfa412200de2203bb9423820f06d00e7fea4a70ea779174b2e392a` |
| historical source policy v3 | `c6294f7563b89ef00fc897e881e77a14d8603c20f878899378577e9fc97b6072` |
| Hugging Face source triage v1 | `a1497ea246d2c7ea4c3a70b758fe3079c424998f503a1b91522b865f212f65b5` |
| Hugging Face declared-derivative card auditor v1 | `6a88e8d22f4bdfb3653c54748f35354dc0a68d557cdf1cbd9adb28747d82bc71` |
| Firoj high-quality female derivative audit r3 | `d742cbaffb79b144dba0d73154ae08b358137b8deae30d84691eacbdfe84222a` |
| Firoj 16x OpenSLR54 source-expansion audit | `cb87e914fb7a4376aedb63af811f0f37c5bf1e003113b58a425f7d1a73a04649` |
| spktsagar OpenSLR54 cleaned-derivative audit | `530019438373cb07981255da5dae10d1a453b3ede360bdbcda0d16cafc1edac0` |
| Chhatramani empty-repository inventory | `6179d31b19757aa9ee5194e277e5ab777c077bc966e1fdcdcbeac6e168935d65` |
| Hugging Face minimal-source-card auditor v2 | `30078efee384e5ef7ae0b946adfa614a3ffaf7ec6e6e9403fc9a5bd486e0460d` |
| itsbib provenance-gap audit | `87cd52009605a9589d225dafa6dddaff21de4396f22a218fd6c28a0cce3adf9a` |
| iamTangsang OpenSLR54 provenance-gap audit | `dc7d069f4b53c2798bc06203ce71680d83e8ce487248a7273b133246e5a5af5c` |
| rishi cleaned Nepali ASR provenance-gap audit | `3c2e42a6f03dfb1d24b7ec9bc27ba5e818ecbe411e78e4b9358d56fdbc5eb52f` |
| Hugging Face inventory audio-identity auditor v1 | `f4125811c99e54deb38bb1961c705b6563f7985040359d71ce655dea4ce3ead3` |
| rishi audiofolder exact-identity audit | `fd394d0c006d099c1d7930343c0811cef963f1abe6b2c409e333478c7576b560` |
| 34data v13 missing-card inventory | `49cd98a91330cb4dc1abaf71fa6b464cfb45d308766dce490e6c79150b994f8f` |
| SumitMdhr NEPALI-ASR missing-card inventory | `5c86a0a4490fc14b680177a3486c01c2cc64c436eff8cfbb69e740dfbb4211e2` |
| Hugging Face minimal-card family auditor v1 | `5d0763af9e6c1da5ce1fe7a7a908dc467388e000c5a3b4ff259d07f8a7171344` |
| lilgoose SLR54 parts 0-4 provenance-gap family audit | `85ffadbdea8afdddb589bc6bd630c4c26259ef1bd1715a8e10946538214218d7` |
| lilgoose SLR54 uncapped family discovery | `9901cabd5256f13673aeda4d0da7109507eafc1ac6d2cc42c255f3a8150dccac` |
| lilgoose SLR54 parts 5-c provenance-gap family audit | `1b7cf1d3dfe5ce3378be289330bc7851af73d67afc5920090eab8550223de987` |
| Hugging Face empty-source-card auditor v1 | `1b5fb5efff13c33fe3ada74c47f92ec2da1fec679d79fb9a13e62e259bc32276` |
| Sonish asr_nepali_0 provenance-gap audit | `4535cbe9471dbed3f7a4c57263325317d31670b0822b354ba1b855fc18b41e06` |
| Hugging Face authoritative audit-registry builder v1 | `a0a6d277c7cfd78b1553d2e489da7924244a8f18dd72f003fe8cbbebe987ba89` |
| Hugging Face authoritative revision audit registry | `c72ec8c022121348f9e746564a2bc0d0b8807e71a6ef2de3ed38476a11c32a7b` |
| Hugging Face audit-coverage gap builder v1 | `0d41088444ba1e69b47666d018954844b1b4d8c76c29c6d9c9de2e741f73c86e` |
| Hugging Face authoritative audit-coverage gap | `d1447ba90169c1f30ffadf33156c1f187515aeb3e9920fc0527c8e10d73f1000` |
| bounded Hugging Face inventory retriever v1 with LFS pointer/content verification | `19b265689edb9c3175ec958d7753ddec5d0b64fd50b68c7645483bb83e892c06` |
| Hugging Face paired-CSV inventory auditor v1 | `8efb32791f8d17d66b4989d6c5155c7465c3cede63240c9065064732e626b577` |
| biplov-thapa Nepali TTS manifest/inventory audit | `1876cc54aa1e4dc41803e76cd5044a2775c6fc78a993eb7b9eedf0157b00776c` |
| lilgoose podcast provenance-gap audit | `0e1c59398632c4c5a82c0443ac13f47fb11581db184d48871f8b4e4dd6b5c0a3` |
| Hugging Face deepfake-pair manifest auditor v1 | `6c6a7da222a06acd3f02b72fff8874a9932d201ec7eb77495b3c48f83145ba34` |
| Nepali deepfake pair/OpenSLR43 filename audit | `574f1f6592164b26e555e5fd6e9a0f43ea3c1408188e0c3d62d94fb3f0373b1c` |
| bounded Hugging Face revision-file retriever v1 | `e685752769b32c06a46b372e98d3d28e9d1e029c135694a19df615b1a4a50ee2` |
| discovery-bound Hugging Face card auditor v1 | `1604b97bf1ae5f19606f866092718b817d0814c2d9805879bba3de9a92eb6a1c` |
| Rikesh SLR43-named provenance-gap audit | `13216eeb55c6cdfff843f28c2515f3a527eb88461a9223b5f6a4773ece2566aa` |
| lilgoose SLR43-female provenance-gap audit | `5390f76ef77bc4f5e0623d626edc2c9153b0cd51e640c88eedd8d0b2341d5417` |
| cardless generated-audio manifest auditor v1 | `04a6bc144075b1e4c8eae648eb839d63fd57ec9a83866d1e3271ea0ec2b5e163` |
| Dristi Parler generated-audio exclusion audit | `fc1a2242b45c4e9b98cea835a91ef508b2e5beb6ecd75a3f59776b79a14f6f81` |
| maharjanabeeral Nepali ASR provenance-gap audit | `f240cd809d73d15ff017ddbe23910541c18f91df8d8b68e89bd4241344a90e56` |
| maharjanabeeral new Nepali ASR provenance-gap audit | `eb4ec97c605e0813e2a9ce28b1058741601259803a880e6d09265b0a0974657f` |
| recorded prose-card auditor v1 | `37c8d86f6c56e6e083a0110c4e45a324241bf7e9e115c3e84210674d26fe95f7` |
| Milana KDJ medicinal speech rights-gap audit | `23b6e88fae5b420ed315cd27bec85a09fc9a8de2467d963edfbc10c4e2503e57` |
| cardless Parquet-manifest auditor v1 | `aa33ff5bba18b933ea6305d4f89958be0ddcc3c726cd0c51d598179d98ba7814` |
| Ashutosh NepaliTTS cardless-manifest audit | `5fb214f777fb9ba51238712d3233e42dad4496419e4ebb7a50af75def19ba36d` |
| lilgoose massive-combined provenance-gap audit | `96a3edbcbd7167effa9bfe608df1d202285ef487f7b0b93859bbfce424981c8b` |
| tag-only parallel-manifest auditor v1 | `b18be5fd1315433034d35be47a3eb142615502836e44eaa56fd3cd70a7b61145` |
| Subu19 Nepali ASR partial-manifest audit | `58af350c26804d02fb20fcd227cd98bdd4643f6bd2b6665731b2c56d431028be` |
| maharjanabeeral compact Nepali ASR provenance-gap audit | `12e97c8076a706b17538523a660b65b127cc61408729aa39da0a2ee3c2ed657d` |
| lilgoose amitpant7-parler provenance-gap audit | `f16c15f1e82fd53d1876db0fdc78d09a9b2052e651b1a9190191a17da55bda80` |
| lilgoose OpenSLR43-named provenance-gap audit | `8f9cac9878468a9b7f2073e68f7d0be241856412e0e148147277abaf35314734` |
| rakshya Common Voice 17-named provenance-gap audit | `5fb5a67ec5a885ac6a1e0fa9b763e16a661d73681281cb0e9e43d69c8339ea92` |
| rakshya Common Voice 13-named provenance-gap audit | `b4f514de0e8a67d66c54bfbf8c78f8c2cae26cbf82fbd928644ef97fac3d20e9` |
| community JSON-manifest auditor v1 | `683b00a3f0aea135a6f28a4aacb97de954e00509c8616913c63c732a1cd6e273` |
| darvilab community JSON-manifest/rights audit | `6595ff239fa685f766c60658f1d8704d817fa7159b2a9090daef73cf67299d17` |
| cardless sharded reference-manifest auditor v1 | `103b7465010ad093166f0b44891926b4db3f62f0e8611d8eb8313b8a58830839` |
| lilgoose OpenSLR43-final no-audio mirror audit | `77939da4d12c55bdf49435df13e7c81f8dc097c47db5d61db7fc13d12be14e9a` |
| sparse vendor-claim card auditor v1 | `0cb33c332e5f7ab57d64f599223daa20d7bc82d2ccaae75eb4b15a3444e36bd6` |
| Dataocean India Nepali vendor-claim audit | `45f44766acfb1df75970572f4e844af7410242520db7c1ffaf5666d4ded892b5` |
| empty Hugging Face repository auditor v1 | `1f6b196143b33acfa0b01aa5c0ba1381d97ceb2e3fa3715f477ae317fa930693` |
| Arun-Shrestha empty-repository audit | `1ccaea70fd20f5a43ad7e7e1442504b2dcf164186d1b74ab1e694787224dfb80` |
| lilgoose emotion-parler empty-repository audit | `9658d4738116bbe6b1be34f654428fd3376b6705a75de0041f7340bedd51ef5e` |
| lilgoose FLEURS-parler empty-repository audit | `b678be8460608ffa239505e544a7fb7dcf2ce0381985261061c48e2f1b1eead9` |
| lilgoose SLR43-parlerfinal empty-repository audit | `89a5b9288a7914892ec30b2cf3d9b72b178050af18002fc1e8f14ecbd816d56c` |
| DipeshKarki processed-ASR empty-repository audit | `b8f057ec28eeae07f69bf890cd8046718c3629989248f7c993090ecfc59289a6` |
| wandererupak improved-ASR empty-repository audit | `d49df558dbae0abaeffc80eb306a959d7b37f35b2d6574592035afd7c558d7fe` |
| yushan-wiseyak TTS empty-repository audit | `e78caccd091239ca059eefc765e5ed2bc207fcaa4119325e63ee35cfe8c6318a` |
| gated Hugging Face schema-card auditor v1 | `aa314ced1b21d52a9eb9b07d8bb4fe5498c3a228b2fd813bd5400123d4484cb8` |
| Susan clean-male gated schema-card audit | `bf8a58357ac650bd27a3b6eeeec8df6e00781cd3f1abe3baafe7b732c711248e` |
| Hugging Face numeric-speech sample auditor v1 | `539d14763cd05151b651941441d7abaa47c0c83c9f68a410c3d6bd8a0e5e1e57` |
| Bibek1129 numeric-speech sample/provenance audit | `971e9587901468d1ac9503418a7cccc129cd0d0ac14fbc70239714291732448c` |
| Hugging Face streamable materialization auditor v1 | `df81ed9f633474126e722cad86a68bf5adaaf422e3cf3e00895e8b3a33071662` |
| Biplov streamable materialization/nonadditive audit | `e84aef0d28b14f9d5c8c2210bbbd31088e3f7aadb6beb1e753b8c2d2e9911e27` |
| Hugging Face mixed-source materialization auditor v1 | `842ae31ba6fa68adef3a7bfd7e679ad59e0b5ba688bc2e69137e1d556d9b909a` |
| Pujan exact-revision mixed-source/nonadditive audit | `238c21e03c877e4b04e6932a47f8f11c5af54b5027329e5bf4e820232691fdd6` |
| Hugging Face existing-text-overlap materialization auditor v1 | `92b4aa9d8c1d3bc24492c270b3e0164f140354503ba512fa88401f0433d24c45` |
| Kshitiz exact-revision existing/text-nonadditive audit | `8d508b712263af747e269c71d9fe7146a294702f1b7e2741c3af2b021896fc70` |
| Hugging Face full translation-audio provenance auditor v1 | `25513aacc9c57efe7d0ae6fd6e9446f8fabb69f4bc2a457d37555fc926cbc405` |
| lilgoose translated-audio exact-revision audit | `bbfb5a1951984f0a00902c823b87c986c2fee4b3ec507056e2d2ba86da83ee01` |
| lilgoose small translated-audio repository metadata | `c431985a1f2b1976dd718f5b00a1d0355fef32af8fc7da57ffcfdc919ca47178` |
| lilgoose small translated-audio pinned source card | `f1968d6e2357b3ee1610d2eef1a1072413f6d3dc533f05b08f796b99ad5752b1` |
| lilgoose small translated-audio exact-revision audit | `6ac1779bdc173d95ee54e0e005a6f41b726ba23fe403aeb92aeab20b3896db85` |
| Hugging Face declared OpenSLR43-resample auditor v1 | `6483ac254bc68abc518119e58d82da87ae0edb0e5cba8a501fd6ff064a5efb2a` |
| Firoj OpenSLR43 22.05 kHz repository metadata | `9d9e6a1bedc31d0d79510cafcdf23671cb3d692af230227b845d3ecbcb615120` |
| Firoj OpenSLR43 22.05 kHz pinned source card | `2554ee58f66ef05a68c5a7ba98b0772c403933badf5e701ff2b036aa163b51ff` |
| Firoj OpenSLR43 22.05 kHz nonadditive audit | `c94ef05a9c269cf2210609aa94d645018836d83d7ae86cf05add80288d61453d` |
| canonical source queue v1 | `f7c9bd7ef12068d0ef831bb2dc35e5741e6b87ac1015fc9a97057dd0f84eac9e` |
| active acquisition queue v2 | `60f2613b1d75e71cec78356527c041e81f7f7df0b1aa5e7ee7c46e9a66207ca7` |
| historical acquisition queue v1 | `44639cf692c5fc262c07cd67ac2341ec74f02e8f1dc854530f28686b13ae0a49` |
| procurement lead metadata and terms audit | `5451a0cf54026c2c0451b89b8aed081a8e749e7649e0b095746e186afab3b2d7` |
| vendor RFI v1 | `386886dce83505898f5be741df99956135ea9e8e1fe144a1a49e6b68a109d913` |
| Defined.ai generic data license snapshot | `a5ba4e38dcddff9a451dbc044bd413a5f2c65771d3241a2bbc587ed15b707676` |
| LDC-IL commercial undertaking PDF | `a5feb0f108128c8a6fc8394f213777418ef4aaf893697e00c1027e41b238a6ff` |
| commissioned collection plan v1 | `5c858835eb271aaa6d03ac41121f0180bd30539528c93ab34004bcc8ebb6a989` |
| commissioned intake auditor v3 | `dffdaa18b3a6f48ab70026dc6552e504664ea8a2e5e1eb8fa9ab23ce2168a92d` |
| commissioned intake manifest contract | `d9a9f9fbc0345acf20ef71a34edf3d983337fdf9c2e92afe04b93e2cb39c26d0` |
| commissioned rights ledger auditor v1 | `f85abeba8a93f68f34137a6ec3b41d01c6f395fd0f265885de86c77ad9361714` |
| commissioned rights ledger contract | `da55898548600190b6874f597bf9c7f80fe3869b441fe1b158cd94c7a444a826` |
| commissioned prompt manifest auditor v1 | `f9a7702ad0c40ad7c3a15a1ca8cdcc6126543c9737fd48813d44526db74dc3fc` |
| commissioned prompt manifest contract | `2efd925169811f43035552a1cd86e0995499f6bba1cebd167b0e72672b729fd2` |
| commissioned prompt review protocol v1 | `d9883e9d354fd2900ce82270cbe2d9df35e1bac6f0dc7812e1bba168d1641885` |
| Nepali prompt-source queue v1 | `96755b06a420762d31da0dd9579a8a732be32529fc3ccf506ad0ead3eda350b5` |
| Nepali prompt-source queue auditor v1 | `55daea8708bea67b670c73a4f9cf8203f80866230fdb3a439270d7915b4b5b6f` |
| Nepali prompt rights audit | `e9f0ab5ead854e89babaed691a454419b50285abf0688652e075a29523e90fb2` |
| commissioned prompt assignment plan v1 | `b3e044ee9d02043e78f481b37300941950fcfb13f7053e5ac949fe9bbdb16077` |
| commissioned prompt assignment auditor v1 | `60eef11e62fd078e13a876c6c690a7fc7b6f390cc8d90fe1000b397fcc491af1` |
| commissioned prompt assignment contract | `b84cb41da05aacb895bca50f4c26395c5909e36d66e09ebc151e779578881774` |
| Nepali prompt authoring RFI | `b0f3688db151974b8b77c52949f820956b31e64b38b246cb8fd4c75791ed0a02` |
| listening-review capacity plan v1 | `707e3bc644e6b663bfa3145295d1b1eea1e6967791903b2396960aa17d957e66` |
| listening-review capacity auditor v1 | `b74a4d2ffbc6870b8a1594c458b047a6f6714ac671e2535bffcd196fda8855a0` |
| listening-review capacity contract | `70c65089930e56443f1833051e86c9947422fb5d993cb0ad1553a731b73bc00a` |
| listening-review capacity audit | `17cb98490f6fbdb7878af91e2faa350746d1e3ef9bff9759cba878ccaa10c23d` |
| external action queue v1 | `91ef7250b468506bac556162d1b591949e162cda3a7a84e58702fe93a8a574a5` |
| external action queue auditor v1 | `ba225929a46f50ab0409bf3dc0aa533be697ee6fc9036b55fb22c574df5014c3` |
| external action queue contract | `668a8971307de8a44dae524ce66c55ebd66868b059e7de4ec6c05884a279e156` |
| external action queue audit r4 | `4c42aef05bdf367626c43eedf891e6fc1bc34d13e5411df9923a3747a2090972` |
| external action completion-evidence auditor v1 | `cc195d4cd4bf95db35f50aa1034bdfbeb40f59fd70a7e5fc815b9cc6b84851d1` |
| external action completion-evidence auditor source pins v1 | `09814811292a85c1449a5fe779618dc259702b3fea36bd9a975ad673e9defa4b` |
| external action completion-evidence auditor focused tests | `ab5cf32c05f9225da063f6b46f76aa31363596140a4d4122ff707e86db17b289` |
| external action completion-evidence auditor readiness v1 | `d59222e87319fd6d6710dc8f5ac39a558f2338cf1ebe4a71f8723e2b44152e8d` |
| external action completion-input template builder v1 | `2cbf3d45a58315084c3b869a5cba78f14b5c6a3771d25ae3469e576aa45b5cba` |
| external action completion-input template builder source pins v1 | `dd80155a778cbc10c27a194b482a68ece6bf54f4be5d5779fbe2a3adc20fb961` |
| external action completion-input template builder focused tests | `623fab7f5fcbf0236a553fcd9512dace70818d499a17d04e2347c209fbdf0448` |
| external action completion-input template builder readiness v1 | `4ad402e66919747191d579dcd34fcadc7c525ad84d37c8fa5cef9683bd45b2ec` |
| external action completion-input packet builder v1 | `3ddb42da03ee91ef61971296aa3347cfddcd7bf1d60d62368012cda75182c754` |
| external action completion-input packet builder source pins v1 | `1e59f19c4eb130f20f50280864a3c969c2d975d494d2730ff67ad04b14daa835` |
| external action completion-input packet builder focused tests | `b39f5e2e602bf183f05bccf3fb16c221a342d92f9ea7cdebefca5dd86042c88f` |
| external action completion-input packet builder readiness v1 | `0207502521f98f6966b1ce041316e1bd53273903ae5c83bae3a082a67615262a` |
| external action completion-evidence builder v1 | `e7d9ca5ec1b9c7194d587f944f3a5208f43c6ef6ada429f772fa66387cd850e6` |
| external action completion-evidence builder source pins v1 | `dce803905ec4afc2b79d9c0af7c2a801a121bbc7c56471eae8e640f1e6fa48b6` |
| external action completion-evidence builder focused tests | `0ce7abbb92dad658634bc4f4fb060faa40d4d92800a2575851f46cbb016ea02f` |
| external action completion-evidence builder readiness v1 | `8b54d5556f23827a00bbffa4753651a772898e8ea93b438747d824c3e0d49671` |
| external action completion-evidence packet builder v1 | `fe3f40fa3fa37be0937f640416a9fc788ad42be7b5b63906010b7eb607c93673` |
| external action completion-evidence packet builder source pins v1 | `ff806951dab393341fa3be9c45f98b6bf33b9af79a29232ec6af42ea1e6bd84e` |
| external action completion-evidence packet builder focused tests | `e152d485baff631a4d49f4926315eeb9ac9660ec65ff924289f8f38a00c51616` |
| external action completion-evidence packet builder readiness v1 | `58c1f2ade8103cbe2845d2331b52cbda843aedd9b6c5cb4a6700acb88de79a7c` |
| external action completion-evidence packet auditor v1 | `2dfb9b71d4daf4895d1b6ba6e523d439e8c54180d748aa26d6fec35710dcfddb` |
| external action completion-evidence packet auditor source pins v1 | `1a27357b473f997ac99946b0d77029f1f1a27782fb91ca28b5c472617ec3437e` |
| external action completion-evidence packet auditor focused tests | `88d3216d32acc728ab18108753c2e4cbf6f50f459c08c5707d582ce1e83050a1` |
| external action completion-evidence packet auditor readiness v1 | `d969c0e3505e3319746d3b0234537e524602e14c7a90179021d10ffb94a7ab12` |
| external action queue-revision authorization-template builder v1 | `0fb3392fdd58c8518881ac1e300c23ed45481c4da3f32809598b2ef1f11e736a` |
| external action queue-revision authorization-template builder source pins v1 | `d0d30c4c7738239973bf0b27eb0e1e5db040b3ae99366ce6d34c5687be1970eb` |
| external action queue-revision authorization-template builder focused tests | `d77aabbec2bb16e4382c1473094ec40278f7c51fe93254b16a3b73bd058e4657` |
| external action queue-revision authorization-template builder readiness v1 | `65dadc2158d7e867400d7d42eceb165938c3d280c194fc0da40d9fdab2ba21e4` |
| external action queue-revision auditor v1 | `4a3abc647b380d7e170e280247f081a461537ce8e43da4d6d856c1e1bd178db2` |
| external action queue-revision auditor source pins v1 | `b57673f7676cc81dbf1e400d5eddf971cd5b19750e3d82a49ed71985c4480010` |
| external action queue-revision auditor focused tests | `998a23ef6f392e53ee9040363b2a9ea84a50b8508a8de013f16c7c9e5b41af40` |
| external action queue-revision auditor readiness v1 | `47882b72c8b2416904dc4f2c1beae9d79e6b52db8b17c66c42279a20cdf56d52` |
| external action queue-revision builder v1 | `8ffa1e89ed88e7544a8b525213fd5c52c4adc33a41b0687e6f45b6e67a644c22` |
| external action queue-revision builder source pins v1 | `7d1af383509aa31c903b5be426fd0e32d4505498975e64600e0eefcad8a680e2` |
| external action queue-revision builder focused tests | `26e1d0231912f290cee6e41fea8ba5188e07e9e6323f4152a7c0197ea1dc3729` |
| external action queue-revision builder readiness v1 | `6f5453169ec6cfb20a158bd6aa4caced71652293ccd8ce7a8afa156504a0abee` |
| external action queue-replacement candidate builder v1 | `b8ea8d5328abc2d84091ecd1112cf94fca037a63ae100731fe0ae80f1a8d223c` |
| external action queue-replacement candidate builder source pins v1 | `82afb85e7bb608272a957c43ba0819fb8a1eccd4a248ecca2124e14b09692085` |
| external action queue-replacement candidate builder focused tests | `3722611bcf8a9438a61202210e8b2dff05377c6942931d26185d98b850c5fe7d` |
| external action queue-replacement candidate builder readiness v1 | `7544223ef15bc8df5d4b36081e2c677e0a18d4e7e7fb9ea1d6dce85569974a63` |
| external action queue-replacement candidate auditor v1 | `2c5974dd3bc7126bfb9cc1960a20562b1a92072f755e48bc5143888f5d07c595` |
| external action queue-replacement candidate auditor source pins v1 | `e9a90df280ce13d500fe89195257e55e340eebb2b68a2d310da2e0207ad4e7c4` |
| external action queue-replacement candidate auditor focused tests | `b80603ee26f70db2cd28fc3581e3f072492011fb67ba0de4bd0edf7263e296e4` |
| external action queue-replacement candidate auditor readiness v1 | `13e45078c9c62b02a66e6aaeb6f2dfe67840bb2e4f81b0bec3905529f8637055` |
| Nepali listening-reviewer staffing RFI | `c0c8794c257d56207960eff007fd7aee2b0b181a199c84e5f7c4d1f5e583d68f` |
| historical OMAC-staged AST music/noise scorer v1 | `445cd038e8577ffac8b82473b4298bc815f413e1abdc0502fad14a72caa9c054` |
| resumability-hardened AST music/noise scorer source | `60fb9d561e01d1ffda4bc8202e1106918fe951bf888a570499f5fc9bbb30e4a3` |
| historical OMAC-staged AST pilot runner | `6fb691f713d6948d251b0b82eda8432bfd1507f31bf2638f36e0af8477397c65` |
| future pinned supervised AST pilot runner with process-bound sleep guard | `ac94cc69fc9a2bcb0e2ed4af41d38aebec291f56b2ac02a17e008d252268b910` |
| historical OMAC-staged queryable reproduction runner | `4f6e7c6a5ef382c5f3f9b491ce97aa833358a18aaf7a9a8b7de24b8181a0344a` |
| future pinned supervised queryable reproduction runner with process-bound sleep guard | `1f3355386cc93e37f03fc6bc5c54af5fbc97bbd17932781f58264dca15356ac7` |
| historical OMAC-staged post-transfer audit runner | `fa55d9c9f23671454aa4e1095b4987788d424481cbcd02594b9def14c3da8ea6` |
| future pinned supervised post-transfer audit runner with process-bound sleep guard | `f0484badf209a43b814926b9ac76a52e7adba3e7b4153290d0f07eb74a76eca7` |
| historical OMAC-staged basic signal-quality ledger source | `ed35763ee49a60f38c7467ad713f22d18dfb3a9198e1cabda1744a77523838d2` |
| future validated resumable basic signal-quality ledger source | `7d6466d96fcfd17f450d5478fca9d62c3907e555c6739bad4c8a2832215e6b24` |
| future serialized omac full AST and quality-contract runner with process-bound sleep guard | `ca08948c6c549baf80c047654ef17a15a45ac164ab7515ebd8ebf76ad937a182` |
| historical OMAC-staged WAV PCM fingerprint ledger v1 | `d7a66b3da913e4b7935861af2890c77a2cc9a113eea63ee5be950776a3cd1d25` |
| resumability-hardened WAV PCM fingerprint ledger source | `dec0384d2e025fba5790d95e507975f4eec8cbfe57c75230678d5237d3ac4d16` |
| historical OMAC-staged fingerprint audit runner | `1d8917669923adb44ffd26fa1e57d2b4440fbeb3ff8a201190afc15cc564a3b6` |
| future supervised queryable fingerprint audit runner with process-bound sleep guard | `66fd3853ae05f973128d8139619b38d0c5c9e4e9ff4a0791b6e3968531abf9b0` |
| local-only OMAC downstream sleep-guard readiness record | `9a955c3d1202d048fcfb119db6492c8ca8b3e8f3b36889e286ba9b96fff56828` |
| strict listening-review export converter v2 | `da7d008330a5102b5d2bd96b897af138c4d6d11d4a23af26024970d4fa5b58b2` |
| strict listening-review export converter focused tests | `f921726d0bff8a9de22cab523bca39a1da4ab383fb97c227fa1d9735dcf0596a` |
| queryable listening-review auditor v5 | `14c17783ed04b58c8d641fab5d82ba37f16d60888b3ffd7b8e5d56ff09584d34` |
| queryable listening-review auditor focused tests | `295311485b5fca18ad21c1c229ac918a56463589138a0bb9531e1104f065d9a8` |
| queryable accepted-audio source-map builder v1 | `0111191d3aab6eab305d361eb90a4a666ee5a71ab292c038dbded23ac5ef916f` |
| queryable accepted-audio source-map builder readiness | `30ff77bfeb6c61c96362c21e19a8ea1e0469b55be09896fa88a4e28e81ee52ac` |
| queryable accepted-audio object stager v1 | `715d665a2cbe459e8efa6676e3b52c3d082f1afb214885eef58d18c9ff704ccb` |
| queryable accepted-audio object stager readiness | `08c824504723d7b064f8de7b9acbb0b90db324d5a6b089d3fb4eb381d396889c` |
| queryable accepted-audio object-ledger builder v1 | `ba4d45bc6c437ddf37530be465db9ae90abab2bdb8a3e134f4c79b2abc7a41a5` |
| queryable accepted-audio object auditor v1 | `4b99caf4a0521f9087ec513389a2274c5c8271241c7c9db27ecb3326012f82ea` |
| queryable accepted-audio object-ledger builder readiness | `fecc394f2c17b6f149717f281c15e791cf8179043d365304ad360cef5c787ab1` |
| queryable accepted-audio packaging-chain auditor v1 | `4c64ab71c48b10eeaabd2a75fc78c5e2466643650b5f7b8a9f8ab75bba178f28` |
| queryable accepted-audio packaging-chain readiness | `1bba940930af9d57550f45deb82e89d7e410975d1909e4dd7205b9db4a6c4913` |
| queryable accepted-audio remote packaging runner v1 | `a4e1927d8faf5f7b2eb4884d7a7babcc784036287e62690f75b6c624512cade9` |
| queryable accepted-audio runner source pins v1 | `abb10cd03d421198d3b58de346876c1df525a6278562d1718ca5cc8b3b146e25` |
| queryable accepted-audio runner focused tests | `d68852d3a6292124c9cd1568169f7cfc6bb90d1abc41307739fd3ba4f1c24dc5` |
| queryable accepted-audio runner readiness | `d07e48abc34e829b4b960e6071ed5775eddf1871f496016a39f57d94a2d47a3c` |
| queryable aggregate counting receipt auditor v4 | `b3f7671f9998889ff7e6dac12a78d36714b75437bb31a95857c9db9d24f4c97a` |
| queryable aggregate counting receipt focused tests | `790278531d8233999f7dd4ce2f7aaf527c3f21733a68058ca4f4db906efc35b5` |
| queryable aggregate counting receipt readiness v4 | `823ff7ed708040d0d5d6d7b34c86e46983adc69c63a13ff2bcca3ada767840a2` |
| queryable listening-and-counting receipt runner v2 | `6a4e84e81249d9ee7137e570d31cdff122bbadff1735a79be5711c758c32c494` |
| queryable listening-and-counting runner source pins v1 | `1aea3ca5dbb6faba0b5ded5a2063e5738dd2d8b357428efcc2ddc94ec4e7a25a` |
| queryable listening-and-counting runner focused tests | `4dafd0faf819abeffa5337cc54294e2295f4f5678d4a3c68913cf2e8d64a78f6` |
| queryable listening-and-counting runner readiness | `79df7b57739e8975e231521657d8ceafa073239ce0854bc5a81840588b88f1f1` |
| queryable listening-assignment builder v2 | `322e61936c9a3aa168b0ac68eecdc0cac71eb0e48dbd61c7ca637f7cce766068` |
| queryable listening-assignment builder source pins v1 | `5b773a79874347965fc43a7588f6b383603c8c22297a04252d57ff346b10ef57` |
| queryable listening-assignment builder focused tests | `00ee29c92940a5e3b8068d623ddf5101d79de54bb6b3554a3cae4ab24b047660` |
| queryable listening-assignment builder readiness v2 | `1b17e97fd6577ccca82c56be30edbd04b97b71ae34aa850afdf25b52ca37541a` |
| queryable listening-review UI builder v3 | `bae1c590172bfc3bdc84da1202b49a0ecb0da875679d6f99a3aa30c9cbec6921` |
| queryable listening-review UI builder source pins v1 | `7a8ca57aeb5e27b90f9e63c74d947595251315e63efe8c14025023b84be9ee75` |
| queryable listening-review UI builder focused tests | `04d771eda7199b561da78278e05d9d823b4c9e8985476dc7d315b1dbb8dfb8be` |
| queryable listening-review UI builder readiness v3 | `9e9e8552be45c97a1d4f4f88e07162963c785633592b5d16f5c8b26d2e22556b` |
| queryable listening-review UI-registry builder v2 | `6910e0c44cab922acd02b610a3a4f3485dcdf1e25a622c20defb8feed641b9b9` |
| queryable listening-review UI-registry builder source pins v1 | `553c74dc2587cb11ffc162bce8b15778d2b5489384c69acd216385b9bdf9efa1` |
| queryable listening-review UI-registry builder focused tests | `41259504eb60fce4e283d6352ff739893c0d00f7b01bc28bd42efad2bf45e22b` |
| queryable listening-review UI-registry builder readiness v2 | `e9e8ca8335d54de6aab228bf8326f22ba8d2a49f7de25429ff088c32d4a9b941` |
| queryable listening-review handoff auditor v1 | `4f3563dbddcf3e24f1d26c7b8ed09dd98b6edf76746ff423cd72cc3453cd5bbe` |
| queryable listening-review handoff auditor source pins v1 | `d41281b5b78137b0385cd5c531cd6e7c69c8025a6e93f092ad8136c57935eefa` |
| queryable listening-review handoff auditor focused tests | `2caa375b68ea2708f945f23b4bf87f7495761338f8c83a955fe8dc82c544c382` |
| queryable listening-review handoff auditor readiness v1 | `6d6e71fe0fe230cfc64ee11cabf51c69852dbb12d89a1688bad384e8218f1588` |
| queryable listening-review progress auditor v2 | `3936c54f48bd2760bc5828bcf5e81135888980f72adb12a752bce6c722b91ec3` |
| queryable listening-review progress auditor source pins v1 | `82a09be405a153e9719e4f9e1f86295153cca22d3cb24125b545efe7e1bb2c54` |
| queryable listening-review progress auditor focused tests | `0837d23caea3354991fd018e527bf465023f3e9b5f7bff5d286e6e8fd8f6483e` |
| queryable listening-review progress auditor readiness v2 | `94242dd9d2b270c4ff1d00af8913e1bd556f32a6d9e58729c5197dfcf5163e75` |
| queryable listening-review progress continuity auditor v1 | `9db575ab9c5eb66222aaa6a7edb152b1987c60658e1f8253bb977bbb3d7204b8` |
| queryable listening-review progress continuity auditor source pins v1 | `9ee11c893f05baecc68913d189ec1c8b3e8446bcc2c0054c117c181b1422e8e7` |
| queryable listening-review progress continuity auditor focused tests | `b88a260915e2ec26188db2848ec39c5892b578c02d96e1e30bdb7b2c93718058` |
| queryable listening-review progress continuity auditor readiness v1 | `cac4692c57688a4f9200fbd3dbababcafc1fc296bb6adb24e3fe73cacb50c212` |
| queryable listening-review progress chain auditor v1 | `e67155292d7727fce36c8e48e05dce7f2ae1bfcfd4287b9ffc7af94aa4806aec` |
| queryable listening-review progress chain auditor source pins v1 | `43cf5c2d65be6c75fe2392448c294d3f39b3588dca1538105c31a70d0dd0cf96` |
| queryable listening-review progress chain auditor focused tests | `8a00c852e9a62b0fdd4943569b2013ed3bcbe498cc982bb879ca2fd5b9cac697` |
| queryable listening-review progress chain auditor readiness v1 | `a8ae2bd28675f08be8a86ad12273bf53afc50b322c2f0cd47e754274965291bb` |
| queryable listening-review progress chain manifest builder v1 | `8775924cdcad0399bc8feb61b306087acb31b6c3f9646bf7f64402d8e01081ab` |
| queryable listening-review progress chain manifest builder source pins v1 | `5ba0b2a628d6db24e57f80d6394af26f6c9aeeda88a236cea090623d71ad63a1` |
| queryable listening-review progress chain manifest builder focused tests | `e99688f1286627629ee2ce90ae440ee2b512ef9f74f3f27f11e3e668b8ee9e30` |
| queryable listening-review progress chain manifest builder readiness v1 | `6de518f0ff2dde15be0a15b474addfaa8fca9747c1f792b142df81328cc7b0d2` |
| queryable listening-review progress cycle runner v1 | `f2fb5047fc117573e60b6e66135f4e53d9c946a8f8b592f49926e4d3a77b1486` |
| queryable listening-review progress cycle runner source pins v1 | `d24942322bcc51192ac30da0fbb6516637363b869970868903ac0fd2967e9758` |
| queryable listening-review progress cycle runner focused tests | `adec5ebf6c0889a2c5e17ffaa35bcbec53b32160a113951b74ce8b94fe735882` |
| queryable listening-review progress cycle runner readiness v2 | `49642483c0ed2dbfde0a030b9cda92e991c0ced593134ddd6d2330d56834c486` |
| queryable listening-review progress cycle recovery auditor v1 | `1e08f403391820cca430e3e5aa7a8a7eba1e608a0b6b8126e96b233a1daaf4bc` |
| queryable listening-review progress cycle recovery auditor source pins v1 | `043c2914f46ea12ed64d0d74a59d2354b9d97735272b99858b51a9ab3a043dd6` |
| queryable listening-review progress cycle recovery auditor focused tests | `973af436749dd60646f5ece47fe742fb44d51b7ecead5368412155f84eebe47c` |
| queryable listening-review progress cycle recovery auditor readiness v1 | `0cdb7669812a997cf53cb998c391ee0bfbf69ceaffc78b0005c530107f42a3bd` |
| queryable listening-review progress cycle recovery decision auditor v1 | `9b20d6d8b5da84156e1c50a0b1de310c08b9240ff04ae7380a275172432e9935` |
| queryable listening-review progress cycle recovery decision auditor source pins v1 | `87834ecb08ba37e9e37cf47d8edc3ea98963243f031bbfddbdb4fd2ffdf5f5d1` |
| queryable listening-review progress cycle recovery decision auditor focused tests | `57d19e0ea3f954a92d71fad9e9fd4dad9ac4cb23f7c3e3de946804e764dc8c76` |
| queryable listening-review progress cycle recovery decision auditor readiness v1 | `4e331bbe210386e5e44c6ea6cbf072ac6fb34e9b84d1a860895b8e71553b04d9` |
| queryable listening-review progress cycle recovery decision builder v1 | `7c7e682e96acd24e51cabe9dd9521fd300b51709eb66479d407e9c629dd45b61` |
| queryable listening-review progress cycle recovery decision builder source pins v1 | `fa1671bf249bf5ec6238a6253c91ff14f7f82249460ec066c20f3b82ecf5c0ba` |
| queryable listening-review progress cycle recovery decision builder focused tests | `0a1445efbf0d05a3afd105aefec3143c484a2afd08e863c00f9f9eb6f0482727` |
| queryable listening-review progress cycle recovery decision builder readiness v1 | `d9764ef18622e913f97d8c15eb33a2adf86a9c5d5519d3c7d968bf692d9dede1` |
| queryable listening-review export-registry builder v3 | `72b77ce05bb0891791a21e095784fcc15188f7863748c511e6915db02245b42c` |
| queryable listening-review export-registry builder source pins v1 | `fe03882b1da443a75f105f30affc639fe5d5711fab6e1568d38a5ef1d4e095f5` |
| queryable listening-review export-registry builder focused tests | `95c3dc238228ab51561d8562ca538beeac80359cab049482d5cf264b8ecf2a2d` |
| queryable listening-review export-registry builder readiness v3 | `b1e0e43ced9a0b7a51b220a1b05fc8bbb9d7295c525e5447df00a0a77330b5ef` |
| queryable listening-review assembler v3 | `d86e7b96f9ca4af6dd4ce99dd71f511fa0b5fc9d71b23e5df36a53471ec4818e` |
| queryable listening-review assembler source pins v1 | `c3f657d9b0bfdabd66aaa17f66e6e95b441ec3c72118d3390012f83d4fec8bae` |
| queryable listening-review assembler focused tests | `bde8abff97447e69251164b9d52acf334dfa203faf3f6bf40eedade355d7e87b` |
| queryable listening-review assembler readiness v3 | `e90229cad90759327c082fd755f349b193514ec5fbeacc55e081410a66c32c04` |
| Nepali clean-TTS listening protocol v1 | `bac193c8e4a91a7b4e345101537d32ef353cd73fd5ca93656d15dc3446eb8bb7` |
| IndicVoices stratified review manifest | `d088bd2bfac6f8f81e007c952f9e54ad190c9e09151ede17f7b3b21904b5ead7` |
| IndicVoices stratified label summary | `70ab4c7f475eed376ef92c2161a8799c5bed4900e857b1eeab08303ffdd2c01d` |
| IndicVoices severe-risk review manifest | `5f801debe88baad450a9132e39eca2f467ab11abbd3680f826733947575d6b40` |
| IndicVoices severe-risk label summary | `229d80b2059cf29c4ccfd8f49d8a484566112a04db85f0f9c4c3acfadfa844fa` |
| IndicVoices queryable bridge contract | `eeeadd6e77dfc109e37b6765c1698672f7199b2455352be2bb7ceb1082a3f3c8` |
| canonical OpenSLR143 archive | `c915cf2ba7af8b289322d02c87294b6e60bf16ecd5eae1c3c48427b2215069b1` |
| OpenSLR143 candidate manifest | `86f11f2e17aef5d0093b3c807ec80b7eec935a0e7818751181dff2bab5430de8` |
| OpenSLR143 basic signal ledger | `11473f2f80d381d24b50bd33aef5290612cd91d69403cd3aee87b7c54a1a68b5` |
| OpenSLR143/Pujan exact-text hits | `bfd3018782408b519ae18125b7656a1dde0e4de876dfb61063287d57b7868738` |
| OpenSLR43/Pujan exact-text hits | `65855c3aacd4412ed61d2b5b2342bbba0b1e5166906f82defd536cc84e7da729` |
| FLEURS `ne_np` pinned inventory | `c97390eef82c4a9cb707fb24d9b97c052bd8aba124ca4511d3c5153b1486d651` |
| FLEURS metadata retrieval manifest | `0b6ede3147ca90d5f173cebd9b5d62cafa4c25d2001054e2076dc425f096fee0` |
| FLEURS canonical metadata manifest | `113c91ef40a92dc57ad01622e1269254e437b4fb5c5a9f002acb7a46d48eaad7` |
| FLEURS/Pujan exact-text hits | `02bb6bea94af74763aeb3724282215994899b3ae42de57aebd04534578b57e2d` |
| FLEURS/Pujan source-key hits | `586bcb9a633fd85df313c84c8f8465ba408be482fbe7429834d1b6965c117591` |
| Common Voice 26.0 official page | `a20c100057c559b64980d07799f994b3a7afa61355d28f13c58dc7958f4e538b` |
| Common Voice 26.0 page inventory | `878308e801b90c3530e213d4285485e241f8b1d27cac0503651e15cd17e0c811` |
| Common Voice 26.0 access audit | `08e11122b7cdf3b4e206af68804a7c61885ccc45d6331c38ce1cb527e756844b` |
| Pujan Common Voice-shaped reference subset | `34288146b5276ec9092de716196e22934257e2441313cc12eaa4ae39735201b5` |
| Rasa Nepali pinned inventory | `4a6d2bd7b915b3da78a813b65fb3609d7f111b57c3c31e7589f7dfdf6a057a8b` |
| Rasa support retrieval manifest | `5d2b1c2789a30d8d5720b322251967aac06efa138829402362115b0e6f84e9da` |
| Rasa pinned source card | `42b4b954ee62a55f026673ad001cb01ce23a7b81ca957f0a2a2805f9419d44d8` |
| Rasa source-card audit | `b1dfe22f78013e6f44c5b7b1747e2b7a77f0529a0c0712c21c98632371fc6043` |
| InfoBay single-channel inventory | `b1910383b36420dab8d28220ef77a6e4e366471360d75d460d2de95f564838ab` |
| InfoBay dual-channel inventory | `2bc667f1d38e5927e7c37dde1f981dd40f6bb7d2a81dcfd4d2317d4d279d6f4b` |
| InfoBay paired-card audit | `b4cb4556ba7c5d5adcd584068fcd96bdab56015816baf4c1c4f65b21ce19f47f` |
| Hugging Face InfoBay pair auditor v1 | `68887c87520aef02e10501578624e876cec920a3f1bcfe8dba848720ffa87918` |
| InfoBay authoritative paired vendor-lead audit | `6045b4371c7a340b0313875f5fc32093490d0ba4e853a1930ad77069cde9136d` |
| authoritative Hugging Face discovery baseline v2 | `1160c406a6aed85f5c05b3826d57c1eec50e18762580ce906f8d513386b863c8` |
| timeout- and retry-bounded Hugging Face metadata discovery tool | `941497a434136b9f92b9513642be52d81da8d43e6d415e007e5a2d4e3f2a672a` |
| refreshed Hugging Face discovery | `9833298661a2e82bc2811c9dea7f485e0d8c92609ccbf911b98f6d3f85d2904f` |
| refreshed Hugging Face discovery summary | `95291ce16815d0289da4f0e09ac3ba9f6406b4f2e894e970d6e5472981cd413d` |
| Hugging Face discovery revision-drift auditor v1 | `1d4b1e3350e41720985afbf2ecf88242389c4ecb2721834ed278b4bdb3e15171` |
| Hugging Face main discovery no-drift audit | `7fc2e759fc4a04043dc94879d795733d20bd0c52ff178771b681ee2cdcfae643` |
| 2026-07-19 refreshed Hugging Face discovery | `9fa6351ce5811582377d7588ebe57fbcb8333d35aa51571a53b631b793809345` |
| 2026-07-19 refreshed Hugging Face discovery summary | `913725a03f06462f435da7d62e2f12580e1ecd342a83685060e72ce24c2fadc1` |
| 2026-07-19 Hugging Face main discovery no-drift audit | `1f216a6e208b844ef4287eef34481c7f26cc6ae36f65b52edeb15c3dfbea20f6` |
| refreshed supplemental SLR54 family discovery | `f4e13d89eeefed2a9293e7adcbe92548a4f3bd3bc1792cf8936d404fe4bcf846` |
| refreshed supplemental SLR54 family summary | `8e98f76268e68e95b9d0156b58063b62fd48668baa5000c1d57d14e005457106` |
| supplemental SLR54 family no-drift audit | `1c0432208666ccf6999a65c1feb793091fa72ae80258c2d23e4ac1f583861737` |
| 2026-07-19 refreshed supplemental SLR54 family discovery | `044ccecfb7c8b4df415a4872e1966259d49dcbf70300271903af46eb0889bd95` |
| 2026-07-19 refreshed supplemental SLR54 family summary | `1605286468566d90e07588b7741a1d2088bc9691c6a85712c6bdb610db2a4de9` |
| 2026-07-19 supplemental SLR54 family no-drift audit | `ec208b9b7bc166c1c75e50b45e46f447e74db7f6897c9ece5b68008f89fe5a9d` |
| expanded 115-repository Hugging Face discovery | `1777b6989c6d85e621d6efecf6abe1f5aa182d0bb43108825efed87772b3794f` |
| expanded Hugging Face discovery summary | `53db062da34b8ec6258b362a84e9768cd10ef68fc825043a367a70fbd3887146` |
| expanded-versus-baseline Hugging Face drift audit | `b3df76e864a5090e54d995a8ab123722fc626645e8682d4724561553260d4762` |
| expanded Hugging Face revision-bound coverage gap | `512ba9505e52589d99b6d6f3422e6136da18d35a5fd50594a5828c64ebd99d94` |
| expanded Hugging Face triage v1 | `7a43f33a832aa81b75060dcd9becb2dfe26d9444fc391c13d055a905115b0778` |
| public-video-excerpt Hugging Face card auditor v1 | `8d80487cf242594f69f185441d7e4819d7ef5c76c049ba18a2015a9c045b3276` |
| saileshbro Nepali code-switched ASR inventory | `9a16177c9174266c9bf9b3e3250eb57a251a2b5da30d17f97c188ac91f0fc806` |
| saileshbro Nepali code-switched ASR pinned source card | `96d2b2990d702e385662ce93750467bca24f0694d5e8219dda79c9e7e374901d` |
| saileshbro third-party recording-rights hold audit | `c4de9b3f661cf2200198ad2256bc987ea2b4793a4d12444615cc8eb315c399b6` |
| no-audio Hugging Face ASR benchmark auditor v1 | `fc82fd078bd93b9e3481cc98879324db670e56902e6b6aa15da55c38cf9399c1` |
| sumanpaudel Nepali ASR benchmark inventory | `a235039245b6d54d9b815c04fcb4a19dbc8c428ce43b10d709ff1c5f0d3dfee2` |
| sumanpaudel Nepali ASR benchmark pinned source card | `4d7cb45970edb4c0b4d8ebf0c6399f2996b4eff4168a8e7847067b911c6aa724` |
| sumanpaudel Nepali ASR benchmark payload manifest | `6c19bd701d46df1a66acbc6def9523b3971ee5b8662ad551d8ad6fe0ee370f1c` |
| sumanpaudel verified non-audio benchmark exclusion | `9057f0ea65baed497a52bad88df6abfe430f5e5e44143301314948345f8b13aa` |
| lilgoose7777 SLR combined TTS2 inventory | `503b5d2d92bbbfee03c281d5d6b7fae41f2b58cec7b6be5957931f677ddcc710` |
| lilgoose7777 SLR combined TTS2 pinned source card | `de5c700f43884b07a5b923d4674c4f9072ece34201d4e03013be31855c52f736` |
| lilgoose7777 SLR combined TTS2 provenance hold audit | `38f433e189eef4e14d4955e543b887aaf59ccd1910e18503d538327fd828ee34` |
| lilgoose7777 SLR combined TTS inventory | `67820c41bde17787cf6a072ab9db25845b16ed507940d07986b1d09908f22040` |
| lilgoose7777 SLR combined TTS pinned source card | `d9af748c5a2ba375a383a4fe222b25a39a83612cca8dc3d0d8b95c4b497d38ec` |
| lilgoose7777 SLR combined TTS provenance hold audit | `5a7479898503b0c027de0d800e3e1af111d6103268875556295975b7816272a7` |
| kkarhm Nepali-English ASR inventory | `7514fa3a5583b0bcd631f3c4f26d7897221c65672e82613101c76d2ef6a4f4fb` |
| kkarhm Nepali-English ASR pinned source card | `6117cbbb709202e554fd948152df59ffdab8725946d7d437b7eb4cbb8c3db454` |
| kkarhm Nepali-English ASR provenance hold audit | `366440250c3b88484f52817b52c408eb78b0de8eb5342e95e9fa4631bfa7db19` |
| Hugging Face exact-LFS-payload clone-family auditor v1 | `37a91b1d8a9f0201992ab88dd5173e751fa6169a6e08d33315bf3e36432f7d42` |
| kkarhm Nepali-English code-mixed ASR inventory | `84a999df6b9a13c91ff674452c4a469b9f42c34ac475c9b0bf948428322a03b3` |
| kkarhm Nepali-English code-mixed ASR pinned source card | `c4d741bbe379fb8b58f7c4c4fa262a221dd344abd27a4d04753b00e84e85c7f4` |
| kkarhm Nepali-English code-mixed ASR provenance hold audit | `5f9d0d194fa24b9a76985beac503588bf93abc698a30fc088039c3c89db4e88a` |
| Shyyamsh Nepali-English code-mixed ASR inventory | `0af1c14f09086b41533392e45b51217fca9028d73195fbf4978791abe5314562` |
| Shyyamsh Nepali-English code-mixed ASR pinned source card | `c4d741bbe379fb8b58f7c4c4fa262a221dd344abd27a4d04753b00e84e85c7f4` |
| Shyyamsh Nepali-English code-mixed ASR provenance hold audit | `b19ce1035072e57cc73eb8abdbfa57aff52498026e10c7b3e3d45c89b4dbc44f` |
| Nepali-English code-mixed ASR exact payload clone-family audit | `6e621c228f2777410542ca141090130e983cdf134fd6d1e5f06f23fb28cebd0c` |
| tonibirat Sagarmatha ASR Nepali Diamond V2 inventory | `cbd9dfdfd8764665a71637545b1eb2beca14853ac38934105a833dfaf0240d6f` |
| tonibirat Sagarmatha ASR Nepali Diamond V2 pinned source card | `070f7957c6ab2c701fdfc44985c1d2c539894b07184d9dc2b63887fa0529a06c` |
| tonibirat Sagarmatha ASR Nepali Diamond V2 provenance hold audit | `226d9d3847ef1a5156f074a96f3e7d5d1536f43c9c650484a92f772d63fd4d76` |
| Hugging Face precomputed-feature-card auditor v3 | `49b45cdae1815c6432da19aafaf2218653a09443a4d3f33209a177a99d45fd4a` |
| maharjanabeeral mapped ASR feature inventory | `65c90c83202c50ffca7d2b2e9a1d47435c3db19a3cae58575164b44c711c3989` |
| maharjanabeeral mapped ASR pinned feature card | `e2a80f6b9cf9deae7c7915e66da0ed89db9fda38edecc44fd6ffdd00be2d6a0c` |
| maharjanabeeral mapped ASR non-audio feature exclusion | `2b8d5fcbcaa2c9e6fd0ae15841ea35849ee81e897ee74ba5118db681d930f142` |
| maharjanabeeral final ASR inventory | `7e0029b60f144b52d964aa559498afb2ae334b88b9b54cea43ce4ba8f79b060a` |
| maharjanabeeral final ASR pinned source card | `5e2f21a7710c8329f83305a31daf46d9af49710d5c0e198a6e46272b5812804d` |
| maharjanabeeral final ASR provenance hold audit | `d77e12e73969f5d831715ae45b20b65735b54514980f6c31dc00bf97cdbdcbe2` |
| Ayushma08 cleaned Nepali ASR inventory | `b4e361b47644b5b2df4a6739b4406147241997f911f922802ce1938acd017e3b` |
| Ayushma08 cleaned Nepali ASR pinned source card | `d501f5857e35bbc9b56a07c4cd7b4c7112412fc0da7637dca691d722ee77ec64` |
| Ayushma08 cleaned Nepali ASR provenance hold audit | `315437103a771f883e00e6328b6eaa63a76d0bd23a59fcbe75a383f8333a329a` |
| lilgoose777 merged Nepali TTS inventory | `b8b3588f82a71f477e0712558db86373715518a711b2eba2f1899164c88b9287` |
| lilgoose777 merged Nepali TTS pinned source card | `132d4b34a6a48f7824e5e0ad64a67be00b7c5ba643b44af31f62ff24d0f6114c` |
| lilgoose777 merged Nepali TTS provenance hold audit | `2a67fbfa74d044ad52a5f3082ad88c8bddb1bb0074575755b3292f9b4730495e` |
| wandererupak Nepali ASR evaluation inventory | `276a2f899a70348295609a1548a1f45d26479828c31c25ce6afccfa4dac409e0` |
| wandererupak Nepali ASR evaluation pinned source card | `92189444e6df20bc54b965e98e2e74479d011b593a148692ff613f555fdc20c0` |
| wandererupak Nepali ASR evaluation provenance hold audit | `3f91df61269c991e6d0a00ab713f63c862466f8d87a578da583fb957e0e61274` |
| Hugging Face underspecified OpenSLR derivative-card auditor v1 | `4b40666f1eef598af21c6a6f714e1da8dea322d3b75c20da5689e26f66a9a653` |
| gam30 Nepali ASR train/validation inventory | `876f0455e12b15294142eb008338a0c72b37df26912f5af95fa132556913aa54` |
| gam30 Nepali ASR train/validation pinned source card | `2175e985a1ab2f3702595e2437b98c523b59608755ca407afe9a1fd38c245a9e` |
| gam30 underspecified OpenSLR derivative hold audit | `204771940ed7e8c3cb2f0f129ffc58dd54d0599b3d358b21bdc14217bc0693e2` |
| Bijay13 Nepali ASR dataset 2 inventory | `b5f221e1bddf66deb2e785b7800b7b9178ae73f74d66b3affe66470b109f12cc` |
| Bijay13 Nepali ASR dataset 2 pinned source card | `f5e35dc97f1e0d6f31ff67c6513f782c3aa468d37d855d7bce76b9d9a03d5fe8` |
| Bijay13 Nepali ASR dataset 2 provenance hold audit | `cd50df73ffed25f4b1198ad3115498c69e67a8577a1def683b7efb57fb5059eb` |
| Bijay13 Nepali ASR dataset 2 cleaned inventory | `e7f81cbba2d31e77eac2bf8e17567c5312b1cb7fa44e9ec71e8bbdd7d1a45073` |
| Bijay13 Nepali ASR dataset 2 cleaned pinned source card | `ac77a360665370234b2c34474e4f1c84fa88c3ac8929dc2413a1e6299d35f3be` |
| Bijay13 Nepali ASR dataset 2 cleaned provenance hold audit | `22bb925534d2596b4d21febc6409104b0e795591edf2f67b729e54ce448d44eb` |
| Bijay13 Nepali ASR datasets v3 inventory | `33a6bc07504cf60f417c582759ae6e82d3437373c7d2da99b2acfb1d6e6bd384` |
| Bijay13 Nepali ASR datasets v3 pinned source card | `ac77a360665370234b2c34474e4f1c84fa88c3ac8929dc2413a1e6299d35f3be` |
| Bijay13 Nepali ASR datasets v3 provenance hold audit | `50cb796c3f545c8df0bae0990ad3560801ae73b3e3ec63afd01866bb5a061e30` |
| Bijay13 Nepali ASR dataset v3-2 inventory | `d2bc59b2410bc6075762e9b97fe32f7000a212641aa06064883f824c733e4a6e` |
| Bijay13 Nepali ASR dataset v3-2 pinned source card | `448df27004b81226b05c439971a35954ab85321495a2325b9212909736c06637` |
| Bijay13 Nepali ASR dataset v3-2 provenance hold audit | `cbefe1b0b6c6e5ea02e1723b8137af341e1746870f6a77b9b5bcdafb3737409e` |
| Bijay13 Nepali ASR datasets v3-2 inventory | `ab6ad7775de870e9e6f910c040c177da44485783194d094af44c5c4a3aed2df1` |
| Bijay13 Nepali ASR datasets v3-2 pinned source card | `d4a75939d7b5c78690be87d302154b4cd67cc23e24af0ed745e6367fd4dc6a7f` |
| Bijay13 Nepali ASR datasets v3-2 provenance hold audit | `b6a30b543c68f5b868d57d32449c3551912accf2298c880040489b919dcdfa6f` |
| Bijay13 Nepali ASR datasets v3-3 inventory | `2912b33cd53254b603e0d070209a418e663599a61bb39666692cbd2ccfc5ae2f` |
| Bijay13 Nepali ASR datasets v3-3 pinned source card | `13eba35cc712080b2f1ca501f4aadf659797c280edc6a54ed67421fb38350630` |
| Bijay13 Nepali ASR datasets v3-3 provenance hold audit | `254e5c09fb0c3ec514164c4b2f0d2f3bd7b3699c41bc41dcb4e37a520a91ac69` |
| Bijay13 Nepali ASR exact payload clone-family audit | `f04d986cad47a345b18f0b3066089d3b7b4d5b39454ecb798fb1d128caac8a04` |
| lilgoose777 encoded CC100 TTS inventory | `bcc5bddccdf515dece366d491817a2b777f47fbd17c49c2efa2f201a08910bb6` |
| lilgoose777 encoded CC100 TTS pinned feature card | `3c7e94a0e3c70914c8ccc45548038b323902520bb16f938d647498181190078e` |
| lilgoose777 encoded CC100 TTS non-audio exclusion | `af01432a255b7092ff829d42e9905aab91c60ff2623eb4071bf07483dd755057` |
| Titung tagged Nepali TTS inventory | `342a3ce98f105bc690edce78223a4fdf9b880301a1ef1727a2da1178268ac36e` |
| Titung tagged Nepali TTS pinned metadata card | `f98854e5348b898c60b1d759e8e0374fd1640c79aa26e7052136b23d8f5e4c52` |
| Titung tagged Nepali TTS non-audio exclusion | `7e7258f2a5554479c2bca6b5a12bd27f642942d43f053013dc29b529163abad2` |
| Hugging Face small-tabular no-audio auditor v1 | `3ad9b92a53724435e39ca9fe7f3d3276bb3bd5c479ebabeb73b2de56632d24dd` |
| Oshara Nepali TTS MOS-results inventory | `6bec3703cf11f816a7b7968b56d3ece12728ff1a72d02047afedef956ec0dab5` |
| Oshara Nepali TTS MOS ratings payload | `d3e451205d9c85960f0dc005cd42a12f5aae8953982ecf7e715e82765baf5e2a` |
| Oshara Nepali TTS MOS no-audio exclusion | `1388c56fe1aa4141b8cfa17968dc13331f71af63e50de49aa06ea0d0b8ba4a3d` |
| gam30 FLEURS-derived noisy-test inventory | `50685f4d7bf41bdb9ef75046b7aa28a110c39bcd369b50ca9619b661ace39274` |
| gam30 FLEURS-derived noisy-test pinned source card | `1c10395942baae842774668e7ed3ff318fe4db34c135334b8aa667698ec299de` |
| gam30 FLEURS-derived noisy-test reference manifest | `8e62ebf733c57ce7e09d9d9d491f17cc277fcccca94bbff89f67c5044f3a33cf` |
| gam30 FLEURS-derived noisy-test no-audio exclusion | `01377dc8045c2ca943afd1407baf3b7a5028de9c3e93c4bd0b1f6b949df406e6` |
| Hugging Face missing-or-empty-card auditor v1 | `c42b8053f29d34f2cbe3e282ffd41991ea9e4b04beecb2b39ccfc57b6267f2b2` |
| Hugging Face prose-card classifier v1 | `b8e882f28444c4a8dba8d34f9e29a6b002c0e02e74335a923fe1d58e9b10d295` |
| Titung Himalaya Amrita extended missing-card hold | `cfb39d6f09b7f2a34c35ae0eadda51d156e836bbf93a1996cf93ea4507a5db4f` |
| lilgoose777 Himalaya Nepali TTS minimal-card hold | `f954c7298a252874d759276fc852d14574f31686c830303ec2ff5f0a34e11f8f` |
| lilgoose777 Himalaya Amrita missing-card hold | `0b09a287eb10a7bf9837e41b1c08da8ea2d985b01b2af5496d689b7b2bcf65be` |
| Titung C100 Nepali TTS 2 missing-card hold | `bf3571eb24280a29e11dc175a0eb41955d5982980fa3c6fcf520cd11a136778e` |
| Titung CC100 Nepali TTS empty-card hold | `3d56782272942d1bd8fc50f520e512000827f1ea1da43356e14b9fa034ae85e8` |
| lilgoose777 CC100 Shristi v2 minimal-card hold | `c429b3b97d12e2249331f23a2b394d59eaca1a8040d232639bdc67b296c8c911` |
| lilgoose777 CC100 Shristi minimal-card hold | `c82b13470b6194935a4840ac625b69ffaef5876fd2698a31ae21c35ce806e6f6` |
| Titung Nepali ASR minimal-card hold | `e0cb352702dfc92fb7ea47d49897b0a8ec2c542295677d864e5dfbfbfe43edec` |
| Titung tagged-combined TTS minimal-card hold | `5251dfc799174e9911ba01cd8516b04ff023ba704113ac2ccd6ca255ec80c0ed` |
| lilgoose777 Nepali TTS final minimal-card hold | `1274eb5800b7d902e8a18baad9856c8cc02de9f232566627bfa778103e1dfaba` |
| lilgoose777 CC100 filtered minimal-card hold | `59e71f7ba9603a899045bd630f9d8ed6048106d2f0ce21a2bdb120c452103739` |
| lilgoose777 CC100 filtered Shristi minimal-card hold | `4df53b519111ba43d37c94c7a62a86a5f2668abf020f5bf72de1849012b72c0d` |
| Titung targeted OOV TTS missing-card hold | `6be3f8d8ccc6353b34d66a8efb941f73840c893b470509bf99d88da9e5d5f119` |
| lilgoose777 encoded CC100 TTS v2 non-audio exclusion | `5974bb927c27b0df62ad102de88f1f2318b14785e5e743a30635770f2d875fc0` |
| lilgoose777 cleaned Nepali TTS minimal-card hold | `9eabbe05efa6ae4ac4b35b316f164523f4195cb14714b6ed01bb75523d6b2101` |
| voidash mixed Nepali ASR staging hold | `06ce6928a0b6ca652e741eb4a212ca15962ac36189cdbd2cd850198a38d17132` |
| tonibirat Sagarmatha V3 mixed-source rights hold | `7179478fbe459c934a7132ca2817595bdd639ca8bce5a177149a2df029a3e74c` |
| lilgoose777 SLR54 female derivative hold | `6eb4ad8b6a6d436595059cabf970f192743304fc21b80ddaebb908aedd826c9a` |
| voidash clean read-voice YouTube-rights hold | `cc088fe6af1e1e65a443fafac09a20acabb2197c068c2183a70daa4266f54d37` |
| Titung OOV volunteer-consent hold | `5aea2cca9cf40bfdf8595f5beb5cf2e26f840401ae9d3721059ccb5e2e3ed92e` |
| voidash code-switch text-sidecar exclusion | `bb89ef925f67911b4e82bebd7509c15c0790f28e4ffb35e54256d665a168430c` |
| declared-child Hugging Face source auditor v1 | `48eb1fa398588958a7f2e5402f860942efe93628980eb5befba7e2b039af3824` |
| Titung SLR54 female child inventory | `058f4b6c7a28509e5da6d163e62611e9e98d5a0518cb7d0238859b2f20b27d12` |
| Titung SLR54 female pinned source card | `a5c902b8ba85b184912eb6b24cdb58ba686b73322215a6a6d46deb98333c29dc` |
| Titung SLR54 female parent-rights hold audit | `f9dc5c307c316749ff51aa6c4acca17ee7a06f87066452ec6ff90dbdf07690e8` |
| private voidash package inventory | `957de7fa44f21f226deeb49e02a16ca4f5f65eee0672e387dc5ba0c7191c18bd` |
| private voidash package identity audit | `3a49c4fc58d8703d5b07f79edf1a9381d4eba467e7a3a3f7b7fb67b0601e0127` |
| Aadarsh17 gated repository inventory | `2db29767255e3ea61997596347c5dda77c85c6910b8c21262322fc8b0dd911b3` |
| Aadarsh17 payload access audit | `9e91d6ce90e77a29ebef1890f77837bf5681b1b09787a56014b11b12d39a297c` |
| Aadarsh17 source-card audit | `e1a2b0258faf1417ffc43c72416a6e129d35ff9531e31481cf7973bd174b6e68` |
| k2 transfer manifest v1 | `728d8656734ed1c5952328d740d786bc4da71babe1d083808722d55091eb7f84` |
| k2 transfer manifest v2 | `212b5d4218abc42fa52d944c0de51941c15a703df52d0d8debf3b357678c2a77` |
| historical OMAC-staged k2 transfer-scope auditor v1 | `55dffbdb13832416f662c1690868a8e5c9d1fc1e877280371bc80789d4275617` |
| future single-snapshot k2 transfer-scope auditor v2 | `45432df8395adfc19a6351ca894d92b2c6fe74ffaf297d82cddbc9c34778405d` |
| live k2 transfer scope audit | `1b400960029b73561c7166fecac1dd3898cd68fd1cc870b15c28c3255b093f59` |
| remote job liveness snapshot capturer v1 with native stdout-only mode | `3f35696232250bad86fa405b119c500f8329d4ec77bd86fd2e92798283af369c` |
| atomic bounded OMAC liveness observer v1 | `e0da3083531eeba1efa3702817c5d07e1de6bddd1b820da78c2a8cc36ef92c66` |
| resumable week-scale OMAC liveness watcher v1 | `729fa2942c8866fe97b40dd2df98b16c9c2120a31f7234760970576318c17192` |
| fail-closed OMAC liveness transition classifier v1 | `47f003cebf5b22f31d93c68c2643fb47b38a8b589dcdc8790c55cf33eaffa752` |
| local OMAC liveness watcher-result follower v1 | `205730043ae47dc4ba356417c1602a2f4cc918242acaf4e76aad0028f21f2a00` |
| local week-scale OMAC liveness watcher readiness record | `0faeb179dfe65817e3e2db688f08c13cb0e8ef33351b4e79cda8cc0e7a47cc08` |
| OMAC liveness watcher immutable launch audit | `efdf5b15ca1e9987fd21d2bf10b38f7c1941ab6c531c941b4f859191718b293b` |
| local OMAC liveness transition classifier readiness record | `200b261482e3d5dc5ef3b4a9ccc8fe45946854dd8a9a786f30e90d583103f812` |
| local OMAC liveness follower readiness record | `c9597c408bf06d93508cfd97be15dc8ce7bd11cd846ac94c7afc6790b10a99fa` |
| OMAC liveness follower immutable launch audit | `37c4dcdec7c7189c38aa5d56ba674d821ed03e512ec1685194604b0df88da0ff` |
| OMAC liveness orchestration immutable continuation audit | `33460ce1a26a31ead6211c4eadfae05f64398ae4c97030f9a5bab5541899d726` |
| hash-pinned OMAC strict liveness-audit policy v1 | `73b455affc5f2a7bc11925974e015354f0847fb5b86b1a52a83b43806db5258a` |
| local OMAC strict-audit follower v1 | `dbab85f9f309ee1413b4d8a9e1b08a5995bcad858e22396db13ec6f61d3cce89` |
| local OMAC strict-audit follower readiness record | `b74a3152a1a636dd9acd5146626aeccc78af5381f7d691df89a595808d4801fb` |
| OMAC strict-audit follower immutable launch audit | `7dea2421d9fbedfe1c4615d6ea610554d55b79b6b2a93c5ed93c4702e6137806` |
| local OMAC liveness-cycle receipt follower v1 | `e951b2deee8a2d62c224f9926d4dd2fffcbfab973bbd495b918e40670685aa24` |
| local OMAC liveness-cycle receipt follower readiness record | `e0d09f6625cb261823e3a0d8fc2eaa72dac551721ae2e6a2a43bb0c04a32c277` |
| OMAC liveness-cycle receipt follower immutable launch audit | `045996fba38fbd9b4f3621a6a9aaddbb7e6fc7b89d0cce1bfdc95a83c43479f6` |
| remote job liveness auditor v1 | `fda26c51f36d885605be12bb8e85548b76eb76edfa015724c0a1cb58a4479297` |
| omac serialized-job liveness snapshot | `4b92cae647ad44da39d88975a09b4cbdaff5ac8fe5099e1e55c0a651df77272f` |
| omac serialized-job liveness audit | `3cca7b1a893e20a4e77130c32e092fe1fdc9d775abab24e1bdcdbaf81120f9af` |
| remote job liveness progress auditor v1 with role-aware PID-reuse handling | `c76a4f2fd6a0b9161fdd03201c0790f01cd6f62ecc69b744af0c3172aa99a870` |
| serialized transfer rollover auditor v1 with role-aware PID-reuse handling | `a2c8b996879f86e447ab1bd5a98e690e148719c3451285217377eb1c4df84032` |
| successful transfer phase-transition auditor v1 | `77d0486ef09963b4a001a999fb6cf9b1b134f4f18b8c7a7f3d5dcfba3cf04391` |
| OMAC verified v1-to-v2 phase-transition snapshot | `746966e127074c77647e6b900d306c49be2d6e424b348eb20da512b8e86f1baf` |
| OMAC verified v1-to-v2 phase-transition audit | `783043ba3d2ce10eb4e2307c0169ee125c4d17b44aaed2f8655af86404cf773a` |
| OMAC snapshot-bound completed v1 job | `1e9f17866a042958adc1fbb125d472e9687e925d7ddc38b3a3bef988e9477d7a` |
| OMAC snapshot-bound active v2 job | `f949849e72c848ee35e167a2da1d71cf8b5a217ef2e4b3aa94b7913902206333` |
| OMAC snapshot-bound v2 controller job | `6d4295257ed6c94b4e48abec22801a87cd6986307bd337b2cf4fcf60006791cd` |
| OMAC snapshot-bound post-transfer audit job | `bd2b4fba0a51b1ba43bfd31a92ac258a13a4f20271f18263ea8f4dfdfc413df3` |
| OMAC snapshot-bound queryable reproduction job | `87a5636a81432e862e91793a6e46d8d3c7eb00eb3ee2066f4b0f08961e671394` |
| OMAC snapshot-bound IndicVoices AST pilot job | `54679cb4ccf9aef9ea8609d0aa2f90c2b646723e918ca2053b279605ed469ec0` |
| OMAC snapshot-bound IndicVoices fingerprint job | `994df1e55757047cc3b84f6a601c83ad76e567566aa78cc0d37217332effc99b` |
| OMAC recovered v2-rollover liveness snapshot | `0741db24429101ffec4c5235b9f4f7b93f1126c02d71f28fb06b504941d39eab` |
| OMAC recovered live replacement audit | `15ed2d8aee2fa34b1784757a08f2a8edee7f54621e8132ca1ea3a99a3c9f384b` |
| OMAC verified v2 retry-rollover audit | `49f64f3d09f94463a3cbf0f45778410682541a7bf596e5c15ffc33f651510acd` |
| OMAC snapshot-bound replacement v2 job | `950676cdb35cf0665bd70b5ca2f872b992438eb1171879e8533ae746692615f1` |
| terminal serialized-transfer completion auditor v1 | `ddc72dc91e37033085122e54a3c899256141434e32fa59df3ec6ddda5cd1bb03` |
| remote host week-scale availability auditor v2 with guard/controller provenance, full-lookback sleep-log coverage, and guarded-ready classification | `053ea8d7c804456dd9ba3fcaf096993d180f9bde5a6ac23afa1669c78a3d541e` |
| same-attempt rsync continuity auditor v1 | `2a94a650e28f521d7dfc79787dc7018102e0cde5371fd193abd5e3759c886c35` |
| omac serialized-job follow-up snapshot | `e2cec478e728f56ac660dfe2266dfafec5f39458ee7a703ced1a2ddd46970998` |
| omac serialized-job follow-up liveness audit | `cc32a30e5b75ab219ef9323c87252ad7fc23bb1688ea82a087a3d2d41a7b3539` |
| omac serialized-job progress audit | `5399447a14a8d60b79fd7849e65c7006113b3c58b8a2146ea606eb291e57cf47` |
| omac serialized-job second follow-up snapshot | `0526d397b210cd18d749bf7909cb07214d4e81a925fa3ad438edceb2345ac798` |
| omac serialized-job second follow-up liveness audit | `7b8ef30d13ff30a37643842a0b325ef31fe7b2defb3c3c05d938a09df051bff1` |
| omac serialized-job second progress audit | `2b4e0d7b3d41d89948c96d101c56d50194cd45db19460c12710a2f7207a4e2f4` |
| omac same-attempt continuity snapshot | `e29ab2c25367b64aad28ca50597caf48155fd31128878a81d7ba7e9a085d7cda` |
| omac same-attempt point liveness audit | `c6437900d7c8ad99b94a9f29d4b5aa0e43dc2c0aed092a92bd7a06d575d92353` |
| omac same-attempt continuity audit | `e6e0a4ecbc19b01c267449b9e90039c2a9c79c032614e95a27bde1884ee69810` |
| omac attempt-54 progress snapshot | `8773492030ffb11b64f9e7019377c7577398e973c736624048c530f5da149306` |
| omac attempt-54 point liveness audit | `a634c1a31693fbf363a44ab5bce8f433936a3e5c2baee1790e86a644bbef7fb7` |
| omac attempt-54 progress audit | `e14d07f0ee39e95984736e88ea7ecdd3c469a4b2b4e64b5ec97858465e77d899` |
| omac attempt-54 continuity snapshot | `452d92a2e4df87190263cac3f18ffed6b69fdf1911a6efcd1c95820e17994eaf` |
| omac attempt-54 continuity point audit | `49d6622991e8fbb920605a5e90051029f34a86aac2df6e529addb24be04cc209` |
| omac attempt-54 continuity audit | `15d4ba22f4583f790089a83316f250f5e1a30b1db68b40c8e2bbb73e28674242` |
| omac attempt-56 progress snapshot | `5d6519941099068d59fe2725e46a7f8591d1a7876c96f6b5b75966e8e5b67c3e` |
| omac attempt-56 point liveness audit | `7a8afa7cf2e51cd3fa988bfb178aa11234762054bf1416af97be14cac3fddd01` |
| omac attempt-56 progress audit | `4c53195c6deb688148793034d4ca82ee4949fd774d5147edc84c4096263f0416` |
| omac attempt-57 continuity snapshot | `3b0cef8a230e9fbc4ccee5dad6dfcbaa296080d8c7bcd7958db477702d797b11` |
| omac attempt-57 continuity point audit | `dc27800f3b18ffb8148898a056e97374aa71c68565ea9ff6ecaf3f82d10de18c` |
| omac attempt-57 continuity audit | `40c2facf12c4bbdd7d1aa908b651ad8491f21ffb8ea3d1ab8d679f1ca00ee059` |
| omac attempt-57 stdout-only continuity snapshot | `682ec8e2e059ca265106821ffbf60116a1c87bc5f3c39735724484a4b2393cfa` |
| omac attempt-57 stdout-only point audit | `698f5af59adadde4466a8c21ed42e3a61f7356b44a4e582363caac6dcf8e73b7` |
| omac attempt-57 stdout-only continuity audit | `50cff0bf02fd448005170829eadf18ab48905b733328b745ad59bb025b101dd8` |
| omac non-promoted stale-activity snapshot | `62ee376124b82d7de6fa1dabb50a17a1b74720c2dfac0d3c556068f769a571fc` |
| omac attempt-58 retry-progress snapshot | `116b6d4d50128a7a1a7a80595d4300e654aac066b934ae5ecb4b0042a5424e05` |
| omac attempt-58 retry-progress point audit | `5758e897bddfaf9c67c3c9dd2e5e41eaf14db9e6d074f4d10d2527ab27e51004` |
| omac attempt-58 retry-progress audit | `f740396d449d82158b72d4111dee9b60d044e6354c48bee68c817cf45df3d1d8` |
| omac guarded attempt-58 continuity snapshot | `2ffd2aa17e1d9307a6c326fc8ea1c3d1db60d790bda01acb9ee32e2c3e0d5e82` |
| omac guarded attempt-58 continuity point audit | `c10cf04eed385acdb259322d460111b274aff304aa0a25703b9a0df860620b0e` |
| omac guarded attempt-58 continuity audit | `f0c76a4f0aeadc2f422335f59237f9ad209b9c60e0e0f9a971e804d0102bba0d` |
| omac guarded attempt-59 retry-progress snapshot | `a373fe6d06dae19f42657f26f3480c1a9d9131aa312be4ee6dd11aea89448dda` |
| omac guarded attempt-59 retry-progress point audit | `f64620d3c6d66c70bd8b2d07be581380f676f75cf186d25bbaa519e8acf5579a` |
| omac guarded attempt-59 retry-progress audit | `18a6d62095ba428863d8cf01e19215233bdfa51584afd4bcf229e2cfc3fb53f5` |
| omac guarded attempt-60 retry-progress snapshot | `e0a189e581d198618b947e7dd7e936b8ecbc7dc9a37ff16cc936a750c8c8b471` |
| omac guarded attempt-60 retry-progress point audit | `e8b7a2c6b80e6ba6137b88c80ae7dbf97463339861dd48ced6fc377666cd6753` |
| omac guarded attempt-60 retry-progress audit | `b08f10610578b73753cf01f6b1a839eea79794e53c82238edb2bb82f39c89bf9` |
| omac guarded attempt-61 retry-progress snapshot | `c244220d0369e83b2e7af1d72c6c5fccd64eddd9ce7f58d6e128f94e481f01e2` |
| omac guarded attempt-61 retry-progress point audit | `0996f358d8db075291e6120a63c6fe4ce1465a66907ef2fbfb94bd3e341c9bce` |
| omac guarded attempt-61 retry-progress audit | `d1b8ad7b94e4878d479bedf4b19467e66439a34052585ef7a7c833996c8a546a` |
| omac guarded attempt-61 continuity snapshot | `4ca2e9e6dba65edd9cbb30d61027c64fd24a25db08ff852ef95e1730920adada` |
| omac guarded attempt-61 continuity point audit | `30a56be3f0049686af4ef572a85ce40d42db0908783457c352dbccc83e1857bd` |
| omac guarded attempt-61 continuity audit | `9529c06453f9de54964d6423810f372dcc4cb65dc2f643f0d6351c0ee5ed2168` |
| omac guarded attempt-62 retry-progress snapshot | `8950c1ab557fd584168a40098caedb90eea2089a81fc2f50465e77752030a4b5` |
| omac guarded attempt-62 retry-progress point audit | `0125a52f57f1d406f4d62dec8884845ba609c5d3eb57d8e9f2094e047cb7cec7` |
| omac guarded attempt-62 retry-progress audit | `325d8daa43aa1d92e0a8cfb9e8a61d544126937e17080c6837c0d3a940ff35e4` |
| omac guarded attempt-62 continuity snapshot | `e83c4fc82e230078c601a0b3145c173163b24359acb2a112b602b190e8f5f239` |
| omac guarded attempt-62 continuity point audit | `645b37442a8939b5250a67c4ed0a4fee9554610b667cd629349cf84888d4a062` |
| omac guarded attempt-62 continuity audit | `0e55fd69609cd453e4a4b6286ce4c9fdd5d06c4315937e1bf953e42d73de4057` |
| omac guarded attempt-62 second continuity snapshot | `ebc7cccc9b745af2f1b129a5d7ec15f52105c6a19b8e5f93c328ea85d6d7f18e` |
| omac guarded attempt-62 second continuity point audit | `5224a12e399b9ba980fecbe49ae8b54ea4d452b4d508bf2284d690d1406edc5f` |
| omac guarded attempt-62 second continuity audit | `c2a5f0fccd204db9e5480386ec3789908625078354ae86f385928b8a3fb28fe8` |
| omac guarded attempt-63 retry-progress snapshot | `cf268efebf9e803ffe40d698b6f4ef4a1a044beee520837950d39b32b76c8ead` |
| omac guarded attempt-63 retry-progress point audit | `fa56228ff1e75daa8fe2fba6852b2a9f7bac7619973568e45ef4dc34c358c7b3` |
| omac guarded attempt-63 retry-progress audit | `d16383254550ff90bb1f87a097b772ba64a630865d35c39de2e7611dcc8f99cd` |
| omac guarded attempt-63 continuity snapshot | `702ce4e162b98130542690bee6be29e34c0be70be0b0c0a1300a4bdf5dbb445f` |
| omac guarded attempt-63 continuity point audit | `490df07d252ebc141fdaec2214aa5affaa1c7440b46a0742d0bb3cde00f2340c` |
| omac guarded attempt-63 continuity audit | `f1a0717754141cd5fe1ce2fd60adc39ec7c7f857c508adeb1a08307c3fb24d56` |
| omac guarded attempt-63 second continuity snapshot | `6c19b13d9c3df8c0c8bdc8f59e5bef88b13cd6c913bc1ec61327bc38160721dc` |
| omac guarded attempt-63 second continuity point audit | `fff36937269a2d7ed3ac56125db505edaa447489341f8c4772be2726242c2e56` |
| omac guarded attempt-63 second continuity audit | `d870f1cd3ee054d22d76c534db7d6c25918191a0b71811adccd3ef0660206027` |
| omac guarded attempt-64 retry-progress snapshot | `3522c077d86a14f03dce0588a771f207fa3df983005f1ee0f010cc8b87502d8b` |
| omac guarded attempt-64 retry-progress point audit | `d5f3aed352b9e62b0a6daf0c3b2a1961e3259a919f50443d6ff85c2a95e8643f` |
| omac guarded attempt-64 retry-progress audit | `1e594426a61656ce3e3d5488154fbdd61a42f43f539d90b6943ad31da7ad4087` |
| omac guarded attempt-64 continuity snapshot | `1327cd88dbe42bf2ae5e2efc63f0275ead1a2c05426b3cacc21181de3c8486d0` |
| omac guarded attempt-64 continuity point audit | `2bfc04dc3eee55fe237b3b54712ef292350008ea2f8e5f1444b5ad90ff6767d7` |
| omac guarded attempt-64 continuity audit | `c55ef3ed57de745cf1714955197ffe7d191bfd4f23a548c1fa90fed444980f1e` |
| omac guarded attempt-64 second continuity snapshot | `1849269f652ae8f7a30141a7cd9efaa2c501bdf5d0b098a57837a31255eadf30` |
| omac guarded attempt-64 second continuity point audit | `1101a7b73adcbfacc4d75c569c3aff32fc4f876692bb6888d61a290c83307fad` |
| omac guarded attempt-64 second continuity audit | `bca9ded50d3d0ebbccd3b1a2ca3dad3308e47593c62a205179ce9a3e76d8356d` |
| omac guarded serialized-rollover snapshot | `e8c70a46bbda21714767dbdf9c5a186436706adfd08bb62a72f9681f265886e2` |
| omac guarded serialized-rollover point audit | `1474d434c9fc90fa6b12a28840fded81222f10cc3f4bf9187b370be0e140e5e5` |
| omac guarded serialized-rollover audit | `ae71e7707b0b4eb2d91605772788b9379dfe93449f984a664be5f7e4db5153af` |
| omac replacement-round attempt-2 retry-progress snapshot | `b9d412af9b3d0cc5be15f64347c2b33b91bcee4bcb117261b90172dac5758c85` |
| omac replacement-round attempt-2 point audit | `690be78aaf204b7efd907a409fb819aeac7b47d1a28aa49eed47332972509a25` |
| omac replacement-round attempt-2 retry-progress audit | `127c8e3d6fd6d6805955bf9b6d2b712223e6e4694e8d5b05b7776a91a39dd3f9` |
| omac replacement-round attempt-2 continuity snapshot | `7d4ab31ade121efc2d6cab74f9662792b6401d604b8c75b9a20435fa32f17cc3` |
| omac replacement-round attempt-2 continuity point audit | `7bf1425e988cad6ffdbf7993cefa04147178d638ca945db2486b5b62b5e65483` |
| omac replacement-round attempt-2 continuity audit | `db3cf1fad276873c9091a838b365de186fa2047bdf02cdf98c3ff26ea773fd07` |
| omac replacement-round bounded transfer log | `7363b3088a8ecb454cfb334d1848584e5077ab71f5d3793da51cbcf49bc2f5c8` |
| omac replacement-round attempt-3 retry-progress snapshot | `33ca55ebc720074cbd27427004a3213334e9825a521146740dc1266aa925fb58` |
| omac replacement-round attempt-3 point audit | `42a4dbb4917020dfd0c3a068078b7140317f48584d4882f26ff191651e4c40f4` |
| omac replacement-round attempt-3 retry-progress audit | `69962f2f204119f9bf4fc794bea71405ea5d77f321c7017213725e51bc1a4cc4` |
| omac replacement-round repeated-timeout transfer log | `653302e6392ef6ebeafc397ddab2273d805a5d6d1718980be9d8a87457676ad4` |
| OMAC transport-stall auditor v1 | `ae52820e8ac51e513e2b74fc9162605ecefe538cac1ec0296c8eb42c6b17bd42` |
| omac attempt-3 transport probe sample 1 | `9e9502d937214ce9238827ac3c97231a36455cfaf31238a73efcc3e18d784f17` |
| omac attempt-3 transport probe sample 2 | `17bc10b4fadd2c31d2158a215ee1775c11ac558b384fbd89890b354e5b7c775a` |
| omac attempt-3 bounded transport-stall audit | `3edcfd2b426b10ca4f79673641ca28cba1642bbe74f5e10d15ac6be74c4df7ac` |
| OMAC repeated-timeout auditor v1 | `d56609250620f6032d04c187d67088fc7a602c091930b3d5aa885035972886a7` |
| omac three-event guarded repeated-timeout audit | `94ee08378ccade0d3a5f79888cd8dcf470af7a2a552d93c5f1378671b33e074e` |
| k2 sender-stall auditor v1 | `04686dc514c3140e23a55dd1876b0a79d50e733b836f191c58dcf35f191d52e8` |
| OMAC-to-k2 attempt-5 cross-host binding sample | `e105b1f39f5c2b68d89241d7446eefe48c1e7ff4817051b1a5de3e5b7d0e31b8` |
| k2 attempt-5 sender offset sample 1 | `65b8667f5dd962f730e5e68572e81013ea8ae562043cf9ac64f8ef45897afbb9` |
| k2 attempt-5 sender offset sample 2 | `1075e203259d2d4d07d74deefe772f672356ad4d8d187377a6f466d5ff89bf69` |
| k2 attempt-5 bounded sender-stall audit | `9b72ed825473d48e394c4665d3a9646a91c4741028de7f9b91bf97c3fadb7460` |
| OMAC/k2 cross-endpoint stall auditor v1 | `7601bf47e993c457eb7f2a13cdbfa3f11bb17df01a50c5172477b4270a1d6637` |
| OMAC/k2 attempt-5 cross-endpoint sample 1 | `7c31ddcc804a550dd5367ebfcaef92b7032d2c31b50f2f93d3011812d50c0a63` |
| OMAC/k2 attempt-5 cross-endpoint sample 2 | `02a88985120fc86ce56c1d7e195867ad2fc342aaca7fc70b0b61e428effe6593` |
| OMAC/k2 attempt-5 bounded cross-endpoint stall audit | `c057d5eb28791eb6e1272c52efb20b723b95fd4c7a82206fff1b9446129b15d8` |
| omac replacement-round attempt-4 retry-progress snapshot | `cfbd96df7eaf86f81a16f2b58f6424cc631b46becd6b881af5dc22955e5ca999` |
| omac replacement-round attempt-4 point audit | `ce14bd0cdb11454e9e2f2760f7cc5696ff12a45145863fac88007936445fd502` |
| omac replacement-round attempt-4 retry-progress audit | `87bff358f47784547d83da1eec7fa48be629245a2c7cbbcd327c5d8546a61f9f` |
| omac replacement-round third-timeout transfer log | `9de4dcbc6f2bfa39e40a1cab8d608e4d2f79394ae1a8b3ea43c8c574e0254c29` |
| omac replacement-round attempt-4 continuity snapshot | `e9c8b6ef1f50b7d08b6268066c9a5bcde1e4167eeb10dddf8d9234dc0d0b4130` |
| omac replacement-round attempt-4 continuity point audit | `f5219b4d3b194083a0cae6a7b3ae2f709d1afc7bcde138cf7cbd6088e9028aa0` |
| omac replacement-round attempt-4 continuity audit | `58105094943c79d968bc30f48d26dde8fef7749af12f4bba85cca592600c346c` |
| omac read-only power-state evidence | `67c9b5e110a36c8e5e9ff884164fddf0fce1981a593e3e33eed15ee798284b17` |
| omac hostname-bound power-state evidence | `fbe69ffd71d200f1dc12e5cb87869408baecea3862e56e23aaf1f66a51b357b3` |
| omac pre-guard typed week-scale availability audit | `c30198a76de75ac78e3971016f752b7657e459cad546a442dfacbf1e7490aa55` |
| cdjk alternate-worker readiness evidence | `a42233aca66e67e83eae6b45f05ec475c313ca0154bbfbceddb8eb9dd81bc661` |
| omac bounded caffeinate contract evidence | `8e1b98916738cb2a98b8087a0379d39c2e13ef6ea0f761be3f1f73f738ff079d` |
| omac authorized bounded power-guard launch evidence | `586237148ba66813abfa0da8d74a6e49b57ee4903b4ac605d20e1fdc16c619d4` |
| omac post-guard power-state evidence | `c43bb39be9d713e663ad98101fe4dad1f9c07e406251cb7c843167b7ef03d457` |
| omac historical post-guard typed availability audit v1 | `32de4a7a4ffe83b6daf2a709f1666e43781456305daa0dd4d4abd94babc70cf7` |
| omac initial guard/controller-bound typed availability audit v2 | `c6e49ecd4c1fda31ca3219dffda99bd63d0854f219998163cce26f3a5584c690` |
| omac historical full-history guarded power-state evidence | `d320b035a6f89bb5424ee239e8f1790f4a29baa40a54188aa761daf490afc1db` |
| omac historical pending guard/controller-bound typed availability audit v2 | `a7b6119215639806d3ae96e299beb82c148555422fefe68484b378a3abd9ac26` |
| omac four-hour guarded sleep-free power-state evidence | `46de45e815fbe84fd4743338a55809f54972705de9643aa3e549a3def50f9b1a` |
| omac verified week-scale guarded availability audit v2 | `6d40cdaf6441ec879f3ae1d7e3e68ba40afd9b78545c675e4bc4a1c54cbff73b` |
| omac extended guarded sleep-free power-state evidence | `3d90bfa61dc802b357aa8debb3241294f84110b961abbee2e0e579c7b0c4f4f8` |
| omac extended verified guarded availability audit v2 | `69854a53a5578fa3374cd03353085d49a14be4aa12f947522ba17824da806e00` |
| omac repeated-timeout post-event power-state evidence | `b8c73cbb8a510f259dee4b6ff096cde7a0250c46e72ec80901c4a0694232bc30` |
| omac repeated-timeout post-event availability audit v2 | `a3240f5680210c4d380e2ef71ac6341913e5090c92d2c306824bb98cb7d2a942` |
| omac third-timeout post-event power-state evidence | `170017fb705f9c60bcd9f12ea3f2bb925700c52a0b684b8626e75e05fda08bf5` |
| omac third-timeout post-event availability audit v2 | `b8d88c942436e614e9976363a49a26f39022e6b50e6a68fa77488d839f8e121d` |
| queryable publisher with strict final-quality policy | `d14355ed3a29a9222151d3437040f99c0633367b6d98741c20d35e5e3fdac3fd` |
| queryable contract auditor with strict final-quality policy | `2d2a6a8bafd77a93d4361564ae78df7eb1f42e98c6f5212250256b3aef340424` |
| historical deterministic row-level quality-contract bridge v1 | `93dfb023c7e6911ecca31fad1b1d6afc6e5656206f7d9575e2e1aada4b33970d` |
| future provenance-bound row-level quality-contract bridge v2 | `36aeb8e030691517998c1dc9766b2eabe44fb42804c53f35033024f74ec39bd0` |
| queryable program checkpoint builder with chained v1 completion plus v2 retry rollover, typed expanded HF coverage, terminal completion, OMAC/k2 transport diagnosis, HF revision freshness, guard-bound availability, typed downstream guard readiness, evidence deduplication, hash-pinned receipt promotion, and atomic output | `68bad7039a7364570e801c3c78090404a2506a1cb426d6cf6dd1d4d02043496a` |
| queryable program checkpoint focused tests | `6c42fb92d1263e8363cce935135d7b9a0db4c07ff3bee3dd0646c2d5555ef4c7` |
| program checkpoint refresh with snapshot-bound replacement v2 records, chained phase-transition/rollover evidence, typed expanded HF coverage, current full-union HF revision freshness, historical OMAC/k2 transport diagnosis, verified guard-bound availability, typed local-only downstream guard readiness, atomic observer/watcher/classifier/follower evidence, external-action completion input and evidence packet/template/audit/construction, aggregate standard-audit packet intake, draft queue-revision authorization-template intake, owner-authorized queue-revision audit/construction intake, and non-applying exact queue-replacement candidate plus independent audit intake, queryable packaging/listening/assignment/review-UI/UI-registry/handoff-audit/review-progress/progress-continuity/progress-chain/chain-manifest-builder/progress-cycle/cycle-recovery/recovery-decision/recovery-decision-builder/export-registry/review-assembly/counting-runner evidence, and explicit publisher/receipt promotion pins | `170ca62327e073efc80f0a8c0cd59c897e99c54abc876f7a4bd578ddaf3ec975` |
| queryable checkpoint promotion readiness v22 | `9e0f6e3628f54e1fea2f2f01b6dcc6942ee2492d39662955d31db2492a9716c6` |
| historical bounded client-side OMAC SSH reachability observation | `31d42fc44a9ffc57a5af48ea75cb15b01354d0b60770e0d9673ad595fb833df0` |
| future-launch serialized transfer controller with bounded rollover and child supervision | `1fa7b6d9e4d88899a4357c614c66e2cf3cde0f0cf274b4be7905ee47dd588d5f` |
| future-launch transfer worker interruption hardening | `ece86fc98ce8922d6abd0a2f0fd7c7fe4f2e57d29c1369a0c7e6db9387f7b997` |
| publisher v3 reproduction segments | `41e688c0753ced4a64c4837ed6386c4d56ce9083f2de3597eb373a7c0b31208c` |
| publisher v3 reproduction speakers | `db61175bc5b0274950563c28d3271fc469a29ed365aa92ba132237a632c572a9` |
| v5 rollback segments | `e49d5c1ffa8588bc6c7dce0251aa56137e552d4957dbb3c19cf9c62a2fa6baba` |
| v5 rollback speakers | `a25ca1af515d33e5c857ea2d17beb408aff85511f0a7dbbacab8d88991086996` |

The deterministic IndicVoices-R train bridge covers 41,611 v6 rows and
103.263663 hours. It pins Hugging Face main revision
`5f4495c91d500742a58d1be2ab07d77f73c0acf8` and parquet revision
`695f80ebbc6d6f0d8c2ede5e58944420e5958784`. This closes train lineage, not
quality, listening, rights approval, or final acceptance.

## Counting rules

- Keep gross opportunity, retrieved, machine-gated, human-reviewed,
  final-accepted, ASR-only, and quarantined totals separate.
- Count duration once, after exact audio deduplication and final promotion.
- `permission_required` and `unknown_do_not_train` rows cannot be accepted.
- Never infer rights, review labels, quality values, or speaker identity.
- Never use per-video IDs as global speaker identities.
- New publisher promotions use the `queryable_v2` row contract. A final row
  must carry a distinct retrieval ID, positive channel count, and explicit
  `human_pass` review in addition to the previously required fields. Frozen v6
  rows receive fail-closed null/default values for these new fields and are not
  silently promoted.
- The `tts_final_quality_v1` policy additionally requires `clean` quality,
  SNR proxy at least 10 dB, music and noise scores each below 0.5, clipping at
  most 0.001, and silence at most 0.60. Finite values alone are insufficient.
- Do not include the 294 unpinned IndicVoices test rows or 665 v6 rows absent
  from its strict package without new authoritative evidence.

## Work order

1. Mirror the authoritative T9 inputs to `omac` using a versioned transfer
   manifest, resumable rsync, and post-transfer checksums.
   `continue_k2_to_omac_transfers.sh` serializes the v1 and v2 tranches,
   requires zero post-transfer rsync differences, and resumes interrupted
   copies under new job records. It never launches both tranches together.
   After repeated LAN SSH resets and k2 `slow-wifi`/receive-error events at
   higher rates, the active controller was reduced to 5 MiB/s with a 120-second
   backoff cap and 30-minute rsync I/O timeout. Partial files remain resumable,
   and both sender and receiver stay at low scheduling priority.
   The manifests cover 60 of 63 top-level k2 directories and all 30 root
   files. The only excluded trees are reconstructible runtime state: `conda`,
   `deno`, and `venvs`. `g2p_asr_tools` is preserved because it contains source,
   tests, recipes, docs, and discovery seeds; the 661 MB `hf_cache` is preserved
   because it includes the pinned public AST model needed by the quality audit.
   Historical root scripts are evidence only and must not be executed without
   security review. The post-transfer gate reruns the live top-level scope audit
   and fails if k2 has gained an unaccounted item.
   `sync_omac_tts_program_state.sh` retrieves only the small controller/current
   child/downstream job records and refreshes the central checkpoint against the
   controller's exact active resume job, so multi-day round changes do not leave
   stale local state.
   The read-only liveness snapshot captured on omac at
   `2026-07-16T07:28:39.363287+00:00` proves one live current transfer worker,
   parented by the controller, with 46 of 64 attempts completed and 18 bounded
   retries remaining. The controller heartbeat is stale because the controller
   blocks synchronously on that live child. Three superseded transfer records
   still say `running` although their PIDs are dead; they are stale metadata,
   not additional work. All four serialized downstream jobs have live PIDs and
   recent heartbeats. The transfer remains retrying and is not verified
   complete, so no operator intervention or parallel launch is warranted now.
   This liveness evidence counts zero candidate, counted, and final-accepted
   hours.
   A second read-only snapshot at `2026-07-16T09:28:31.437547+00:00`
   provides longitudinal evidence rather than another isolated process check.
   Across 7,192.07426 seconds, the same worker advanced from attempt 46 to 50,
   leaving 14 of 64 attempts, and the follow-up snapshot contained a live
   direct rsync child with transfer activity 288.305 seconds old. The same
   three stale superseded records remained dead, while all four downstream
   jobs retained stable PIDs and recent heartbeats. This proves bounded retry
   progress only, not transferred bytes or mirror completion. The safe action
   remains continued observation without a parallel launch, and all accounting
   remains zero-hour.
   A third accepted snapshot at `2026-07-16T10:38:48.861547+00:00`
   advances the current longitudinal window by 4,217.424 seconds. The same
   worker progressed from attempt 50 to 53 with 11 attempts remaining, one
   direct rsync child remained active, the stale-record set was unchanged, and
   all four downstream jobs passed the unchanged 900-second heartbeat ceiling.
   An earlier capture in the same observation round was not promoted because
   one heartbeat was 932 seconds old; the threshold was not weakened.
   The central checkpoint consumes the follow-up point audit and longitudinal
   progress audit as a typed pair rather than opaque evidence only. It rejects
   snapshot-chain, controller/worker identity, attempt arithmetic, retry
   budget, stale-record, dependent-count, active-rsync, safe-action, and
   zero-hour mismatches. Its queryable `remote_job_liveness` section exposes
   the current verified 55-to-56 attempt advance, 8 remaining attempts, exact
   snapshot hashes, explicit non-completion, and no-parallel-launch action. The
   evidence inventory now contains 625 unique files, including all earlier
   accepted audit windows.
   A later point snapshot at `2026-07-16T11:28:18.884059+00:00` proves that
   attempt 53 remained inside one long-running direct rsync call. Rsync PID
   42931 was unchanged across 2,970.023 seconds and its process elapsed time
   advanced by 2,970 seconds; controller, worker, transfer scope, stale-record
   set, and all four dependent PIDs remained stable. The dedicated continuity
   audit reports zero attempt advance, no byte measurement, explicit
   non-completion, and zero hours. This was previously the structured preceding
   continuity window and is now retained as historical evidence alongside the
   earlier 50-to-53 audits. A preceding sample was not promoted because one
   dependent heartbeat was 1,133 seconds old; the 900-second ceiling was not
   weakened, and a new snapshot was taken only after the unchanged waiter
   refreshed naturally.
   A fourth accepted snapshot at `2026-07-16T11:56:09.923991+00:00` records
   attempt 54 after attempt 53 ended with rsync exit code 12. Across 1,671.040
   seconds, the same controller and worker retained their identities, retry
   capacity fell from 11 to 10 attempts, and direct rsync PID 44688 was active.
   All four dependent PIDs and the three stale records remained unchanged. An
   earlier attempt-54 capture was not promoted because two dependent heartbeats
   were 955 and 1,060 seconds old; both existing waiters refreshed naturally
   before the accepted replacement capture. This remains retry/process evidence
   only, not transferred-byte, completion, or accepted-hour evidence.
   A fifth accepted snapshot at `2026-07-16T12:45:36.084437+00:00` extends the
   same attempt-54 rsync call by 2,966.160 seconds. Direct rsync PID 44688 was
   unchanged and its elapsed time advanced by 2,967 seconds; controller,
   worker, transfer scope, three stale records, and all four dependent PIDs
   remained stable. The checkpoint now exposes this as
   `preceding_same_attempt_continuity`, immediately before the current 54-to-55
   progress window, with explicit non-completion. The
   first snapshot in this round was rejected because two dependent heartbeats
   exceeded 900 seconds. The existing waiters refreshed naturally before the
   accepted replacement; no process was signaled or restarted. This continuity
   measures process time, not bytes, mirror completion, or accepted hours.
   A sixth accepted snapshot at `2026-07-16T13:54:25.432006+00:00` advances the
   same worker from attempt 54 to 55 over 4,129.348 seconds and leaves 9 of 64
   attempts. Direct rsync PID 46464 was active, controller and worker identities
   were stable, and all four dependent PIDs plus the three stale records were
   unchanged. A first attempt-55 snapshot at `13:49:40.550237+00:00` was rejected
   because the post-transfer heartbeat was 1,116 seconds old and no direct rsync
   child was present at that instant. The unchanged waiter refreshed naturally
   before the accepted replacement; the 900-second ceiling was not weakened and
   no process was signaled. The current typed point/progress pair proves retry
   progress only, not transferred bytes, mirror completion, or accepted hours.
   A seventh accepted snapshot at `2026-07-16T14:05:04.092111+00:00` extends
   attempt 55 by 638.660 seconds. Controller PID 50838, worker PID 50854, direct
   rsync PID 46464, all four dependent PIDs, and the three stale records were
   unchanged; the rsync elapsed time advanced by 639 seconds. All dependent
   heartbeat ages remained below the unchanged 900-second ceiling. The
   checkpoint exposes this as `latest_same_attempt_continuity` immediately after
   the current 54-to-55 progress window, with nine retries remaining, explicit
   non-completion, and zero hours. The observer source was streamed over SSH and
   did not replace any deployed OMAC source or alter any active process.
   An eighth accepted snapshot at `2026-07-16T14:29:37.722190+00:00` extends
   the attempt-55 continuity window from its retry-progress anchor to 2,112.290
   seconds. Controller PID 50838, worker PID 50854, direct rsync PID 46464, all
   four dependent PIDs, and the three stale records remained unchanged; rsync
   elapsed time advanced by 2,112 seconds. The oldest dependent heartbeat was
   815.722 seconds, below the unchanged 900-second ceiling. This longer window
   now supplies `latest_same_attempt_continuity`; the shorter 638.660-second
   window remains historical evidence. Both explicitly deny transfer
   completion and retain zero candidate, counted, and accepted hours.
   A ninth accepted read-only snapshot at
   `2026-07-16T15:44:34.997488+00:00` advances the same worker from attempt 55
   to 56 across 4,497.275 seconds, leaving 8 of 64 attempts. The point audit
   records 110.925-second current activity age, the same controller/worker,
   all four live waiters, and the unchanged three stale records. Attempt 57 was
   already active under direct rsync PID 48161 at capture. The paired progress
   audit requires that direct child, exact attempt arithmetic, stable process
   identities, recent dependent heartbeats, no operator intervention, and the
   same no-parallel-launch action. The observer source was streamed to OMAC
   with its write call disabled, so no remote file or process was changed.
   This remains retry/process evidence only; transfer completion is false and
   candidate, counted, and accepted hours remain zero.
   A tenth accepted read-only snapshot at
   `2026-07-16T16:18:12.486851+00:00` extends attempt 57 by 2,017.489 seconds
   from the ninth snapshot. Direct rsync PID 48161 is unchanged and its elapsed
   time advanced by 2,017 seconds; controller PID 50838, worker PID 50854, all
   four dependent PIDs, transfer scope, and the three stale records also remain
   stable. Point activity age is 2,128.414 seconds under the explicit
   3,600-second transfer ceiling, and every dependent heartbeat remains below
   the unchanged 900-second ceiling. One stale job's recorded PID had been
   reused by an unrelated `sleep 15` process. The point auditor already treated
   it as stale by process role; the progress/continuity and rollover/phase
   families now do the same while continuing to reject an actual second
   `transfer_worker`. Sixty-four focused tests cover the role-aware behavior and
   genuine live-worker rejection. The accepted observer again ran with remote
   writes disabled. This continuity evidence verifies neither completion nor
   transferred bytes and retains zero candidate, counted, and accepted hours.
   An eleventh accepted snapshot at `2026-07-16T16:33:05.019279+00:00`
   exercises the observer's native mutually exclusive `--stdout-only` mode.
   The exact unmodified local source was streamed to Python on OMAC; the remote
   process emitted JSON and skipped its atomic writer, so only the receiving
   orchestration host created an evidence file. A unit test independently
   proves stdout-only mode leaves its jobs directory unchanged. The resulting
   pair extends attempt 57 by another 892.532 seconds with direct rsync PID
   48161 unchanged and elapsed time advancing by 893 seconds. All scope,
   process, stale-record, heartbeat, and zero-hour constraints pass under the
   same 3,600/900-second ceilings. Completion remains unverified and all corpus
   accounting remains zero.
   The central checkpoint validates the tenth and eleventh continuity audits as
   a two-link hash chain from the attempt-56 progress snapshot through the
   latest attempt-57 snapshot. It exposes the latest window and a cumulative
   2,910.022-second observation interval. Typed audit inputs are deduplicated
   against additional evidence by resolved path. That checkpoint revision had
   639 evidence records with 639 unique paths. This strengthens provenance
   only; it adds no corpus hours and makes no transferred-byte or completion
   claim.
   A later no-write snapshot at `2026-07-16T16:52:42.523722+00:00` was not
   promoted. Rsync PID 48161 and all dependent processes were still live, but
   the transfer record and log had no activity inside the unchanged
   3,600-second ceiling; the point auditor rejected it with
   `current_transfer_has_no_recent_activity`. The threshold was not weakened,
   no liveness or continuity result was created, and it did not enter the typed
   checkpoint chain. The rejected snapshot remains zero-hour evidence of the
   fail-closed decision and was captured without a remote write.
   A twelfth accepted no-write snapshot at
   `2026-07-16T17:07:30.022099+00:00` records the natural retry boundary after
   attempt 57 ended with rsync code 12. The unchanged worker entered its bounded
   retry delay and then started attempt 58 under direct rsync PID 49932. Across
   2,065.003 seconds from the prior accepted snapshot, completed attempts
   advanced from 56 to 57, leaving seven of 64 retries. Current transfer
   activity was 23.801 seconds old and the oldest dependent heartbeat was
   446.022 seconds, both below the unchanged ceilings. The checkpoint now uses
   this point/progress pair as its typed anchor and classifies the earlier
   two-link, 2,910.022-second continuity chain as immediately preceding it.
   That checkpoint revision had 645 resolved paths with no duplicates.
   Completion, transferred bytes, and corpus hours remain unverified.
   The unusually long wall-clock retry delay led to a separate read-only OMAC
   power audit. OMAC is configured with one-minute system sleep on AC, and its
   power log records repeated Deep Idle/Maintenance Sleep intervals while the
   transfer was active. Existing assertions prevent user-idle sleep but do not
   hold `PreventSystemSleep`. This is a plausible cause of paused retry timers
   and repeated rsync code 12 failures, but it is not yet a causal proof. No
   power setting or keep-awake process was changed or launched. A week-scale run
   requires an authorized host-availability decision before relying on OMAC as
   the sole long-lived transfer worker.
   A hostname-bound follow-up captured 40 AC-powered sleep events totaling
   3,661 seconds in the preceding four-hour window, including another
   148-second Maintenance Sleep while attempt 58 was active. The offline
   availability auditor validates the raw evidence shape and host identity,
   distinguishes malformed evidence from a valid blocked result, and records
   `week_scale_job_ready=false`, required operator intervention, zero remote
   mutation, and zero corpus hours. The central checkpoint consumes this as a
   typed `remote_host_availability` blocker and now inventories 648 unique
   resolved evidence paths. Eight focused availability tests and three checkpoint
   integration tests cover recent sleep, unsafe configuration without recent
   events, ready configurations, host mismatch, malformed assertions, future
   timestamps, and internally inconsistent blocked claims.
   The permitted alternate cdjk Ubuntu host was checked read-only before
   proposing migration. It has 31.254 GiB total RAM, 0.746 GiB below the
   program's 32 GiB heavy-worker floor, and only 465.099 GiB free across its two
   local filesystems, about 1.046 TiB below the current 1.5 TiB transfer upper
   bound. It is therefore not a viable destination for this mirror scope.
   OMAC's local `caffeinate(8)` contract supplies a narrower alternative:
   `caffeinate -s -w 50838` holds `PreventSystemSleep` only while on AC and
   releases automatically when the existing controller exits. Current dependent
   guards use `-im` and therefore did not hold that assertion. After explicit
   authorization, a preflight revalidated AC power, active controller PID 50838,
   its exact controller command, and the absence of an existing `-s` guard. The
   bounded guard launched as PID 50928, reparented to PID 1 after SSH detached,
   and changed `PreventSystemSleep` from zero to one without signaling or
   restarting the controller, worker, rsync, or dependent chain. The launch
   evidence also proves the most recent 205-second sleep ended before the guard
   started. Availability audit v2 additionally binds the exact
   `PreventSystemSleep` owner PID 50928 to controller PID 50838 and controller
   ID `k2_to_omac_controller_20260715`, verifies the auto-releasing
   `/usr/bin/caffeinate -s -w 50838` command, and requires that this provenance
   span the full requested lookback before assertion-based readiness can pass.
   The initial post-guard capture conservatively proves 120 seconds, so it
   reports
   `guard_active_sleep_free_observation_pending`: week-scale readiness remains
   false until the four-hour lookback becomes sleep-free, but no further
   intervention is currently required. The central checkpoint exposes that
   state; all corpus accounting remains zero.
   A thirteenth accepted no-write snapshot at
   `2026-07-16T17:55:38.160309+00:00` verifies 2,888.138 seconds of guarded
   same-attempt continuity after the attempt-58 retry-progress anchor. Direct
   rsync PID 49932 remained unchanged and advanced by 2,888 elapsed seconds;
   completed attempts remained 57, seven retries remained, and all four
   dependent heartbeat ages stayed below the unchanged 900-second ceiling.
   The checkpoint builder now partitions continuity audits around the typed
   retry-progress window and validates each side independently. It exposes the
   earlier two-link, 2,910.022-second chain as
   `preceding_same_attempt_continuity` and this one-link guarded chain as
   `latest_same_attempt_continuity`; gaps, repeated snapshots, attempt-count
   drift, and rsync PID changes within either chain still fail closed. The
   checkpoint revision had 656 unique resolved evidence paths.
   Completion, transferred bytes, and corpus hours remain unverified.
   A fourteenth accepted stdout-only snapshot at
   `2026-07-16T18:21:53.608285+00:00` records the next natural retry boundary
   under the same bounded guard. Across 1,575.448 seconds, completed attempts
   advanced from 57 to 58, leaving six retries, and attempt 59 was live under
   direct rsync PID 51423. Current transfer activity was 1,010.511 seconds old
   and the oldest dependent heartbeat was 273.608 seconds, below the unchanged
   3,600/900-second ceilings. The checkpoint now uses this point/progress pair
   as its typed anchor and exposes the guarded 2,888.138-second attempt-58
   window as `preceding_same_attempt_continuity`; all earlier accepted progress
   and continuity artifacts remain immutable evidence. Together with the
   typed Hugging Face no-drift refresh, that checkpoint revision contained 663
   unique evidence paths. Completion, transferred bytes, and corpus hours
   remain unverified.
   A fifteenth accepted stdout-only snapshot at
   `2026-07-16T18:38:47.757683+00:00` records another natural retry boundary.
   Across 1,014.149 seconds, completed attempts advanced from 58 to 59, leaving
   five retries, and attempt 60 was live under direct rsync PID 52550. Current
   transfer activity was 84.256 seconds old and the oldest dependent heartbeat
   was 245.758 seconds, below the unchanged ceilings. The latest point/progress
   pair is now the typed liveness anchor; every earlier continuity and progress
   artifact remains immutable historical evidence. The authoritative
   checkpoint revision contained 669 unique evidence paths. Promoting the
   guard-bound v2 availability result while retaining v1 as historical evidence
   brings the authoritative checkpoint to 670 unique paths. Completion,
   transferred bytes, and corpus hours remain unverified.
   A later read-only power capture at `2026-07-16T19:00:48+00:00` includes the
   complete available sleep-event history rather than a hand-filtered lookback.
   Availability audit v2 now fails closed unless the earliest parsed event
   predates the requested cutoff, preventing a truncated empty history from
   falsely establishing readiness. The current audit verifies that coverage,
   the exact guard/controller binding, and 4,540 seconds of guarded
   observation. It remains pending because the guard does not yet span four
   hours and the current lookback contains 60 earlier sleep events totaling
   6,598 seconds. That checkpoint revision promotes this audit, retains both
   earlier availability audits, and inventories 672 unique evidence paths.
   The 12-test availability suite covers truncated-history rejection in
   addition to guard binding and readiness states. No remote state was changed,
   no intervention is currently required, and corpus accounting remains zero.
   A sixteenth accepted stdout-only snapshot at
   `2026-07-16T19:12:03.903937+00:00` records the next natural retry boundary
   under the same guard. Across 1,996.146 seconds, completed attempts advanced
   from 59 to 60, leaving four retries, and attempt 61 was live under direct
   rsync PID 53778. Current transfer activity was 139.692 seconds old and the
   oldest dependent heartbeat was 283.904 seconds, below the unchanged
   ceilings. The checkpoint promotes this point/progress pair, retains the
   attempt-60 pair as immutable history, and inventories 675 unique evidence
   paths. Completion, transferred bytes, and corpus hours remain unverified.
   A seventeenth accepted stdout-only snapshot at
   `2026-07-16T19:25:10.327242+00:00` verifies 786.423 seconds of guarded
   same-attempt continuity after that progress anchor. Direct rsync PID 53778
   remained unchanged and its elapsed time advanced by 787 seconds; completed
   attempts remained 60, four retries remained, and the oldest dependent
   heartbeat was 251.327 seconds. The checkpoint exposes this as a one-link
   `latest_same_attempt_continuity` chain and inventories 678 unique evidence
   paths. Process continuity does not establish transferred bytes, completion,
   or accepted corpus hours.
   An eighteenth accepted stdout-only snapshot at
   `2026-07-16T19:43:02.199025+00:00` records the next natural retry boundary.
   Across 1,071.872 seconds from the continuity anchor, completed attempts
   advanced from 60 to 61, leaving three retries, and attempt 62 was live under
   direct rsync PID 54925. Current transfer activity was 58.307 seconds old and
   the oldest dependent heartbeat was 298.199 seconds, below the unchanged
   ceilings. The checkpoint promotes this point/progress pair, reclassifies the
   attempt-61 interval as `preceding_same_attempt_continuity`, retains all prior
   artifacts, and inventories 681 unique evidence paths. Completion,
   transferred bytes, and corpus hours remain unverified.
   A nineteenth accepted stdout-only snapshot at
   `2026-07-16T19:51:00.653502+00:00` verifies 478.454 seconds of guarded
   same-attempt continuity after the attempt-62 progress anchor. Direct rsync
   PID 54925 remained unchanged and its elapsed time advanced by 478 seconds;
   completed attempts remained 61, three retries remained, and the oldest
   dependent heartbeat was 219.654 seconds. The checkpoint exposes this as a
   one-link `latest_same_attempt_continuity` chain while retaining the
   attempt-61 chain as `preceding_same_attempt_continuity`, and inventories 684
   unique evidence paths. Completion, transferred bytes, and corpus hours
   remain unverified.
   A twentieth accepted stdout-only snapshot at
   `2026-07-16T20:01:31.591894+00:00` adds a second adjoining attempt-62
   continuity interval. Direct rsync PID 54925 remained unchanged across
   another 630.938 seconds and advanced by 631 elapsed seconds; attempts
   remained 61, three retries remained, and the oldest dependent heartbeat was
   250.592 seconds. The checkpoint validates the combined two-link
   `latest_same_attempt_continuity` chain across 1,109.393 seconds and
   inventories 687 unique evidence paths. Completion, transferred bytes, and
   corpus hours remain unverified.
   A twenty-first accepted stdout-only snapshot at
   `2026-07-16T20:15:38.115925+00:00` records the next natural retry boundary.
   Across 846.524 seconds from the latest continuity endpoint, completed
   attempts advanced from 61 to 62, leaving two retries, and attempt 63 was
   live under direct rsync PID 56081. Current transfer activity was 76.277
   seconds old and the oldest dependent heartbeat was 278.116 seconds, below
   the unchanged ceilings. The checkpoint promotes this point/progress pair,
   exposes the two-link attempt-62 chain as
   `preceding_same_attempt_continuity`, retains the older attempt-61 interval
   as historical evidence, and inventories 690 unique evidence paths.
   Completion, transferred bytes, and corpus hours remain unverified.
   A twenty-second accepted stdout-only snapshot at
   `2026-07-16T20:27:56.111284+00:00` verifies 737.995 seconds of guarded
   same-attempt continuity after the attempt-63 progress anchor. Direct rsync
   PID 56081 remained unchanged and advanced by 738 elapsed seconds; completed
   attempts remained 62, two retries remained, and the oldest dependent
   heartbeat was 292.111 seconds. The checkpoint exposes this as a one-link
   `latest_same_attempt_continuity` chain while retaining the two-link
   attempt-62 chain as `preceding_same_attempt_continuity`, and inventories 693
   unique evidence paths. Completion, transferred bytes, and corpus hours
   remain unverified.
   A twenty-third accepted stdout-only snapshot at
   `2026-07-16T20:38:20.421259+00:00` adds a second adjoining attempt-63
   continuity interval. Direct rsync PID 56081 remained unchanged across
   another 624.310 seconds and advanced by 624 elapsed seconds; attempts
   remained 62, two retries remained, and the oldest dependent heartbeat was
   217.421 seconds. The checkpoint validates the combined two-link
   `latest_same_attempt_continuity` chain across 1,362.305 seconds and
   inventories 696 unique evidence paths. Completion, transferred bytes, and
   corpus hours remain unverified.
   A twenty-fourth accepted stdout-only snapshot at
   `2026-07-16T20:49:28.001687+00:00` records the next natural retry boundary.
   Across 667.580 seconds from the latest continuity endpoint, completed
   attempts advanced from 62 to 63, leaving one retry, and attempt 64 was live
   under direct rsync PID 57216. Current transfer activity was 169.508 seconds
   old and the oldest dependent heartbeat was 285.002 seconds, below the
   unchanged ceilings. The checkpoint promotes this point/progress pair,
   exposes the two-link attempt-63 chain as
   `preceding_same_attempt_continuity`, retains the older attempt-62 chain as
   historical evidence, and inventories 699 unique evidence paths. Completion,
   transferred bytes, and corpus hours remain unverified.
   A twenty-fifth accepted stdout-only snapshot at
   `2026-07-16T20:59:19.441931+00:00` verifies 591.440 seconds of guarded
   same-attempt continuity after the final-retry progress anchor. Direct rsync
   PID 57216 remained unchanged and advanced by 591 elapsed seconds; completed
   attempts remained 63, one retry remained, and the oldest dependent
   heartbeat was 276.442 seconds. The checkpoint exposes this as a one-link
   `latest_same_attempt_continuity` chain while retaining the two-link
   attempt-63 chain as `preceding_same_attempt_continuity`, and inventories 702
   unique evidence paths. Completion, transferred bytes, and corpus hours
   remain unverified.
   A twenty-sixth accepted stdout-only snapshot at
   `2026-07-16T21:09:48.171378+00:00` adds a second adjoining final-retry
   continuity interval. Direct rsync PID 57216 remained unchanged across
   another 628.729 seconds and advanced by 629 elapsed seconds; attempts
   remained 63, one retry remained, and the oldest dependent heartbeat was
   227.171 seconds. The checkpoint validates the combined two-link
   `latest_same_attempt_continuity` chain across 1,220.170 seconds and
   inventories 705 unique evidence paths. Completion, transferred bytes, and
   corpus hours remain unverified.
   A twenty-seventh accepted stdout-only snapshot at
   `2026-07-16T21:26:02.238496+00:00` records a natural serialized retry
   rollover. The predecessor
   `k2_to_omac_v1_resume_20260715T062941Z` exhausted 64 of 64 attempts and
   terminated failed with rsync exit code 12 before the same controller
   launched `k2_to_omac_v1_resume_20260716T211657Z`. The replacement was the
   sole live transfer worker at PID 58317 with direct rsync child PID 58341,
   zero of 64 attempts completed, and the same source, destination, and
   manifest. All four dependent jobs retained their PIDs, waiting state, and
   recent heartbeats; the three stale superseded records were unchanged. The
   typed checkpoint reports
   `verified_serialized_transfer_rollover_not_complete` and inventories 708
   unique evidence paths. This rollover proves process serialization only,
   not transferred bytes, mirror completion, corpus eligibility, or accepted
   hours. The active controller still uses the older unbounded resume-round
   behavior; that is an operational risk, but stopping or replacing it remains
   prohibited without explicit authorization while its guarded chain is live.
   A full-history power capture at `2026-07-16T21:46:40+00:00` closes the
   pending four-hour availability gate. It binds the active
   `PreventSystemSleep` assertion to guard PID 50928 and controller PID 50838,
   measures 14,492 seconds of uninterrupted guarded observation, and finds zero
   AC sleep events in the preceding four-hour window while retaining sleep-log
   coverage beyond the cutoff. The first audit run exposed an internal
   classifier inconsistency: readiness was true, but the status branch still
   treated enabled AC sleep as blocked despite a verified guard spanning the
   lookback. That result was not promoted. The auditor now handles the
   guard-spans-lookback state explicitly, and strengthened guard-ready and
   checkpoint integration tests prevent recurrence. The regenerated typed
   result is `verified_long_running_host_availability`, has no blocker, requires
   no intervention or power change, and keeps all corpus-hour fields at zero.
   The authoritative checkpoint retains the earlier pending audit as historical
   evidence, removes the availability blocker, and inventories 710 unique
   evidence paths. Transfer completion and accepted corpus hours remain
   independently unverified.
   A twenty-eighth accepted stdout-only snapshot at
   `2026-07-16T21:57:46.527114+00:00` advances the replacement round beyond its
   rollover boundary. Across 1,904.289 seconds, the same transfer job and PID
   advanced from zero to one completed attempt, leaving 63 of 64 retries, and
   attempt 2 was live under direct rsync PID 59482. Current transfer activity
   was 600.548 seconds old, the oldest dependent heartbeat was 281.527 seconds,
   and all four dependent jobs retained their waiting state and PIDs. The
   checkpoint now exposes this point/progress pair as
   `verified_retry_progress_not_complete` while retaining the serialized
   rollover audit exactly once as historical evidence. It inventories 713
   unique evidence paths. Retry advancement does not establish transferred
   bytes, mirror completion, corpus eligibility, or accepted hours.
   A twenty-ninth accepted stdout-only snapshot at
   `2026-07-16T22:13:27.042038+00:00` verifies 940.515 seconds of same-attempt
   continuity after that progress anchor. Direct rsync PID 59482 remained
   unchanged and advanced by 941 elapsed seconds; completed attempts remained
   one, 63 retries remained, and all four dependent jobs stayed live with
   recent heartbeats. The bounded transfer log separately records attempt 1
   ending with `rsync(58341): error: poll: timeout` before attempt 2 started at
   `2026-07-16T21:47:45Z`. An extended full-history power capture at
   `2026-07-16T22:14:00+00:00` proves the controller-bound guard had run for
   16,132 seconds and that no AC sleep event occurred in the preceding four
   hours. System sleep therefore cannot be the sole explanation for the
   observed post-guard poll timeout. This bounded diagnosis does not distinguish
   an OMAC network path, SSH transport, k2 source/storage, or rsync socket cause,
   and it authorizes no parameter change or process intervention. The checkpoint
   exposes the one-link `latest_same_attempt_continuity` chain, promotes the
   extended availability audit, inventories 719 unique evidence paths, and
   keeps completion and all accepted-hour accounting false or zero.
   A thirtieth accepted stdout-only snapshot at
   `2026-07-16T22:23:22.382011+00:00` records the next natural retry boundary.
   Across 595.340 seconds, completed attempts advanced from one to two, leaving
   62 retries, and attempt 3 was live under direct rsync PID 60703. The bounded
   log records attempt 2 ending with the same `poll: timeout` error before
   attempt 3 started at `2026-07-16T22:19:05Z`. The same worker PID, controller,
   stale-record set, and four dependent PIDs remained stable. A post-event power
   capture at `2026-07-16T22:24:56+00:00` extends the verified guard interval to
   16,788 seconds and again finds zero AC sleep events in the full four-hour
   lookback. Two consecutive post-guard attempts therefore ended at the
   configured 1,800-second inactivity boundary without a system sleep event.
   This repeated pattern narrows investigation toward the rsync/SSH transport,
   network path, or k2 source/storage responsiveness, but it still does not
   identify which layer stalled and does not authorize a timeout or command
   change. The checkpoint promotes the attempt-3 point/progress pair, exposes
   the attempt-2 continuity as `preceding_same_attempt_continuity`, inventories
   725 unique evidence paths, and keeps transfer completion and accepted hours
   false or zero.
   A bounded OMAC-side transport probe then sampled attempt 3 at
   `2026-07-16T22:35:31Z` and `2026-07-16T22:36:54Z`, 83 seconds apart. The
   same worker, rsync PID 60703, and SSH PID 60704 remained live; rsync and SSH
   CPU time did not advance; the SSH connection to k2 remained established
   with empty receive and send queues; neither sample showed an open regular
   payload file under the OMAC destination; and the transfer log and partial
   directory size and modification time remained unchanged. The typed audit
   therefore localizes the observed wait before OMAC payload writing. It does
   not distinguish k2 sender or source-storage responsiveness from network-path
   responsiveness, does not claim a root cause, and authorizes no process or
   parameter change. The checkpoint now inventories 729 unique evidence paths
   while completion remains false and all accepted-hour fields remain zero.
   A thirty-first accepted stdout-only snapshot at
   `2026-07-16T22:52:27.007049+00:00` records attempt 3 ending with the same
   `poll: timeout` before attempt 4 started at `2026-07-16T22:51:22Z`. Across
   1,744.625 seconds, completed attempts advanced from two to three, leaving 61
   retries, and exactly one direct rsync child, PID 61949, was live. A
   thirty-second snapshot at `2026-07-16T22:53:59.497906+00:00` then verifies
   92.491 seconds of same-attempt continuity: the rsync PID remained 61949,
   completed attempts remained three, and its elapsed process time advanced by
   92 seconds. The same controller, worker, stale-record set, and four dependent
   PIDs remained stable throughout both audits. A post-event power capture at
   `2026-07-16T22:53:03+00:00` proves guard PID 50928 remained bound to
   controller PID 50838 for 18,475 seconds and records zero AC sleep events in
   the full four-hour lookback. Three consecutive guarded attempts have now
   ended at the configured inactivity boundary without system sleep, but this
   still does not identify whether k2 sender/storage or network-path
   responsiveness is causal. The checkpoint exposes attempt-4 progress plus
   `latest_same_attempt_continuity`, retains all displaced typed audits as
   historical evidence, inventories 738 unique evidence paths, and keeps
   transfer completion false and every accepted-hour field at zero.
   A typed cross-evidence audit now binds the attempt log, attempt-4 snapshot
   and progress audit, attempt-3 transport audit, and post-event availability
   audit. After subtracting the recorded 30-, 60-, and 120-second retry delays,
   it derives bounded active runtimes of 1,818, 1,820, and 1,817 seconds for
   attempts 1 through 3 against the configured 1,800-second inactivity timeout.
   It also proves that transport-probe rsync PID 60703 is the attempt-3 process
   later recorded as timed out, that the selected progress and availability
   hashes match the checkpoint's typed audits, and that the no-sleep lookback
   covers the complete three-event series. The queryable
   `omac_repeated_timeouts` section keeps `root_cause_status` at
   `not_identified`, completion false, and all hour fields at zero. Adding the
   auditor and typed result raises the inventory to 740 unique evidence paths;
   it authorizes no process, timeout, or transfer-command change.
   A bounded source-side probe routed only through OMAC then observes the next
   natural retry boundary. At `2026-07-16T23:24:48Z`, the OMAC worker reports
   four completed attempts and binds attempt 5 receiver rsync/SSH PIDs
   63080/63081 to the sole k2 sender/parent PIDs 48790/48789. Across source
   samples at `2026-07-16T23:25:22Z` and `2026-07-16T23:26:51Z`, neither k2
   process accumulates CPU time. The sender retains a read-only descriptor for
   `clean_tts_00012.parquet` at offset 1,501,254,930, exactly its unchanged file
   size, while the established sender TCP connection keeps empty receive and
   send queues. The typed `k2_sender_stall` section therefore records no
   observed active source-read progress and localizes the sample to an idle k2
   sender with its source descriptor positioned at EOF before observed TCP
   queueing. It models this as one verified retry boundary newer than the
   selected attempt-4 liveness snapshot; it does not rewrite that historical
   snapshot or identify an rsync/SSH protocol, network, or OMAC receiver cause.
   The checkpoint inventory rises to 745 unique evidence paths, with completion
   false, all accepted-hour fields at zero, and no authorized process or
   parameter change.
   A synchronized cross-endpoint probe then samples the same attempt-5 process
   chains at `2026-07-16T23:47:02Z` and `2026-07-16T23:48:47Z`. Across the
   105-second interval, OMAC receiver rsync/SSH PIDs 63080/63081 and k2
   sender/parent PIDs 48790/48789 accumulate no CPU time. Reverse-matched TCP
   endpoints remain established with empty receive and send queues on both
   hosts. The 1,501,254,930-byte source descriptor remains at EOF, while the
   exact OMAC `.rsync-partial` file remains unchanged at 1,415,467,864 bytes,
   85,787,066 bytes short of the source. The final destination is absent, and
   the OMAC receiver has no regular payload file open during either sample.
   The typed `omac_k2_cross_endpoint_stall` section binds these observations to
   the existing sender audit and records the same attempt-5 chronology. It
   localizes the bounded interval after observed source-file reading and before
   further destination-file progress, but leaves protocol, network,
   filesystem, and unobserved process-state causes unresolved. The checkpoint
   inventory rises to 749 unique evidence paths; completion remains false,
   every accepted-hour field remains zero, and no process or transfer setting
   is changed.
   The repository controller source is hardened for a future launch: a
   background state heartbeat remains current while its supervised transfer
   child runs, and controller state carries that child's active PID. HUP, INT,
   and TERM are forwarded to the transfer worker, which is reaped before an
   atomic `interrupted` controller state records the exact signal, exit code,
   timestamp, and terminal-state source. Dead `running` records are atomically reconciled to
   `interrupted`, and any live superseded transfer PID blocks startup before a
   new child can launch. Each future resume job ID now carries its one-based
   round number, so immediate failures within the same wall-clock second cannot
   overwrite a prior round's record. Controller state also exposes the current
   and maximum resume rounds. Executable fake-worker tests prove heartbeat and
   stale-record behavior, one-failure serialized recovery across distinct
   `r1`/`r2` records, bounded exhaustion that terminalizes v1 without ever
   launching v2, and TERM propagation with child cleanup and lock removal.
   This source revision has not been deployed to or reloaded by
   the active omac controller; deployment remains prohibited until the current
   chain reaches a terminal state and a separate rollout audit authorizes it.
   Controller hardening changes no corpus accounting.
   The future worker source separately tracks the active low-priority rsync PID
   and whether it is transferring or verifying. HUP, INT, and TERM are
   forwarded to that child, which is then reaped before the job record is
   atomically terminalized as `interrupted` with an exact signal, exit code,
   timestamp, and state source. Successful and exhausted-retry states continue
   to clear active-child fields. SIGKILL remains untrappable and is covered by
   the controller's dead-PID reconciliation. Fake-rsync integration tests prove
   completion, bounded failure, transfer interruption, verification
   interruption, and child cleanup without contacting k2. This worker revision
   is future-only and has not replaced the active omac worker.
   The rollover auditor accepts a job-ID change only when the predecessor is the sole
   earlier controller child, terminates `failed` with its exact retry budget
   exhausted, preserves its recorded scope, and is replaced later by exactly
   one live controller child with the same manifest, source, and destination.
   The replacement must have a direct rsync child while stale records,
   downstream dependencies, PIDs, heartbeat ceilings, and zero-hour accounting
   remain stable. The verified attempt-64 rollover now supplies the typed
   current transfer state described above; it does not establish completion or
   count any corpus hours.
   The distinct phase-transition auditor covers the successful v1-to-v2 path.
   It requires the predecessor to complete with exit code zero and zero
   verification differences under manifest
   `728d8656734ed1c5952328d740d786bc4da71babe1d083808722d55091eb7f84`,
   then requires exactly one later live controller child under manifest
   `212b5d4218abc42fa52d944c0de51941c15a703df52d0d8debf3b357678c2a77`.
   Source host, source root, destination root, stale records, downstream jobs,
   and downstream PIDs must remain stable; the next-phase worker must have a
   direct rsync child. A read-only OMAC snapshot at
   `2026-07-19T22:05:15.599398+00:00` now proves that v1 completed on attempt 13
   with exit code zero and zero dry-run differences. Controller PID 50838 then
   serialized into sole live v2 worker PID 83189 under the pinned v2 manifest.
   The captured v2 record has 61 completed attempts and three retries remaining,
   with direct rsync child PID 6011. All four dependent workers retain their
   original PIDs, recent waiting heartbeats, and zero-hour accounting. The typed
   `remote_job_liveness` section chains the transition from the selected v1
   continuity snapshot and the attempt-5 cross-endpoint diagnosis. It verifies
   one completed tranche, not full mirror completion. The refresh also replaces
   stale current-job projections with snapshot-bound v2 controller, transfer,
   and dependent records. The checkpoint inventory is 753 unique evidence
   paths, completion remains false, and final accepted hours remain zero.
   A terminal completion auditor now covers the remaining v2-to-complete
   boundary. It requires a live final-phase controller child before completion,
   one uniquely verified first-tranche record, zero exit code and zero
   verification differences for the final tranche, monotonic bounded attempts,
   stable manifest and source scope, an unchanged stale-record set, and no live
   controller, transfer worker, or final rsync child afterward. It also checks
   dependent identities, heartbeat freshness, zero-hour accounting, and
   serialized start order. Transfer completion remains distinct from downstream
   success: a failed dependent preserves the completion proof but requires
   operator inspection. Fourteen auditor tests cover the successful boundary
   and adversarial mutations. The checkpoint builder now also accepts only a
   completion audit chained to the selected phase-transition snapshot. It
   validates controller and tranche identity, both manifest hashes, bounded
   final attempts, zero-difference verification, absence of live transfer
   processes, downstream status/action consistency, and zero-hour accounting.
   Six focused builder tests include an end-to-end checkpoint replacement of
   the live phase state. No terminal snapshot or completion result exists yet,
   and the active OMAC chain was not changed.
   Ten bounded client-side probes through the configured `omac` alias through
   `2026-07-20T00:27:48Z` authenticated the jump path but timed out before OMAC
   emitted an SSH banner. No OMAC command executed during that temporary
   visibility boundary. SSH access recovered without intervention. A new
   stdout-only read-only capture at `2026-07-21T19:02:39.791639+00:00` proves
   that controller PID 50838 survived. The prior v2 worker PID 83189 exhausted
   all 64 attempts and terminated with exit code 255 at
   `2026-07-20T02:32:55Z`; the same controller then serialized a sole replacement
   worker, PID 7738, without an operator restart. The replacement has completed
   29 attempts with 35 remaining and has direct rsync PID 41367 plus SSH PID
   41368 live on attempt 30. All four original downstream workers remain live,
   waiting, and recently heartbeating.
   The rollover audit verifies the unchanged v2 manifest and source/destination
   scope, one terminal predecessor, one live replacement, one direct rsync
   child, stable stale-record and dependent sets, zero intervention required,
   and zero-hour accounting. Typed `remote_job_liveness` now chains the verified
   v1 completion through this later v2 retry rollover. The historical SSH
   timeout observation remains evidence but is no longer current checkpoint
   state. Terminal completion is still unproved, and no transfer or dependent
   process was changed. The checkpoint contains 1,061 evidence records with
   1,061 unique paths, and all 647 repository tests pass. Checkpoint SHA-256 is
   `c04689b145545e9417335bd286cd08e8f9b395ca8eaa4d020da5c370fb80d71d`.
   A read-only observation round on `2026-07-22` could not recover current
   OMAC state: the configured ProxyJump path timed out during SSH banner
   exchange, direct access to `192.168.10.41` timed out, and the `cdjk` relay
   could not resolve the OMAC target. No OMAC command executed, no k2 command
   was run independently, and no remote state changed. This is an observation
   gap, not evidence that the controller or downstream chain stopped.
   Static lifecycle review exposed a separate future-run risk: the verified
   deployed `caffeinate -s -w 50838` guard is bound only to the transfer
   controller, while each downstream worker can outlive that controller. The
   five repository runner successors now fail closed unless they can start
   their own `caffeinate -s -w <runner-pid>` guard, retain it across waiting and
   active phases, record the binding in every job state, and reap it on exit.
   Thirty-one focused runner tests cover binding, cleanup, missing-binary, and
   immediate-startup-failure behavior; the full 841-test suite passes in
   66.858 seconds and all five runners pass `sh -n`. These sources are prepared
   locally only. They have not replaced the historical OMAC-staged files and
   the active remote chain was not modified. Deployment remains deferred until
   a read-only snapshot proves a terminal chain boundary and before any
   authorized relaunch. The refreshed checkpoint binds the downstream-guard
   readiness record, the non-sensitive external-action completion-evidence
   auditor, draft-only completion-input-template and all-action packet builders,
   deterministic completion builder, and atomic completion-evidence packet
   builder plus standard audit-packet auditor sources, tests, pin manifests,
   and readiness records,
   the draft-only queue-revision authorization-template builder, tests, pin
   manifest, and readiness record,
   plus the
   owner-authorized external-action queue-revision auditor and deterministic
   revision-builder sources, tests, pin manifests, and readiness records,
   the non-applying exact queue-replacement candidate builder, tests, pin
   manifest, and readiness record,
   the independent replacement-candidate auditor, tests, pin manifest, and
   readiness record,
   atomic observer, watcher source and tests, watcher
   readiness and immutable launch records, classifier and follower sources,
   tests and readiness, the follower launch record, the strict-audit policy,
   follower, readiness and launch records, the cycle-receipt follower and its
   readiness and launch records, all five local runner sources, the queryable
   counting-receipt source, tests and readiness record, and the immutable
   local-orchestration continuation audit, accepted-audio source-map builder,
   stager, object-ledger builder, and packaging-chain auditor sources, tests,
   and readiness records, plus the source-pinned remote packaging runner,
   focused tests, pin manifest, and readiness record, and the source-pinned
   listening-and-counting runner, tests, pin manifest, and zero-hour readiness
   record, the listening-assignment builder, tests, pin manifest, and readiness,
   the assignment-bound review-UI builder, tests, pin manifest, and readiness,
   the assignment-bound review-UI registry builder, tests, pin manifest, and
   readiness,
   the independent review-handoff auditor, tests, pin manifest, and readiness,
   the partial review-progress auditor, tests, pin manifest, and readiness,
   the review-progress continuity auditor, tests, pin manifest, and readiness,
   the gap-free review-progress chain auditor, tests, pin manifest, and readiness,
   the deterministic progress-chain manifest builder, tests, pin manifest, and
   readiness,
   the locked progress-cycle runner, tests, pin manifest, and readiness,
   the read-only progress-cycle recovery auditor, tests, pin manifest, and
   readiness,
   the non-mutating recovery-decision auditor, tests, pin manifest, and
   readiness,
   the draft-only recovery-decision builder, tests, pin manifest, and
   readiness,
   the completed-export registry builder, tests, pin manifest, and readiness,
   the assignment-bound listening-review assembler, tests, pin manifest, and
   zero-hour readiness record, plus the checkpoint-promotion readiness record,
   among 1,211 unique
   evidence paths while
   retaining zero final-accepted hours and explicit transfer non-completion.
   Its SHA-256 is
   `8c19f121b5ce5c1f1233e415f1f3fb27a40ee2801428d5c5ced6a13df33b5f08`.
   The local orchestration source now also provides an atomic bounded OMAC
   observer. It invokes the deployed capturer only through `--stdout-only`,
   applies fixed SSH authentication, host-key, connect, and keepalive bounds,
   validates the snapshot version, OMAC host identity, four-job dependent set,
   and zero-hour fields, and publishes the local directory only after all
   checks pass. SSH failure, malformed output, contract mismatch, signal, and
   destination collision leave no staging artifact; signal cleanup also reaps
   the active SSH child. Seven fake-SSH tests cover those paths and require the
   source to remain executable. A live invocation on `2026-07-22` reached the
   configured SSH path but timed out during banner exchange, returned transient
   exit 75, and left no published or staging artifact. The observer has not been
   used to claim current remote state while OMAC is unreachable.
   A separate local watcher now wraps only that observer. Its immutable
   configuration fingerprint defaults to 168 hourly attempts with a 90-second
   local timeout, giving one week of bounded observation without overlap. It
   retries only transient exit 75, atomically resumes state, validates that a
   successful zero-hour snapshot is inside the configured catalog, rejects
   duplicate watchers with a nonblocking lock, and forwards signals to and
   reaps the active capture child. Pending signals are now checked both before
   child launch and immediately after child registration, closing the
   interrupt-during-launch race. Eleven focused tests cover success, transient
   recovery, nontransient failure, exhaustion, invalid snapshots, resume,
   configuration drift, locking, timeout, and signals. The watcher was launched
   as the sole `omac_liveness_watch` tmux session at
   `2026-07-22T01:53:28Z`. Its first 12-second attempt ended during SSH banner
   exchange with transient exit 75. After local signal-supervision hardening,
   it resumed from the same configuration and state. Attempts 2 and 3 ended
   with the same transient result; attempt 3 finished at
   `2026-07-22T03:50:54Z` and scheduled attempt 4 for
   `2026-07-22T04:50:54Z`. The resumed watcher is PID 58949 and used about
   15.5 MiB RSS at the continuation capture.
   No OMAC command executed, no remote runtime state was observed, and no remote
   process changed. The mutable hourly state is not presented as immutable
   evidence; a separate launch audit embeds and hashes the exact first-attempt
   state.
   A fail-closed local classifier now routes any future snapshot pair to exactly
   one candidate strict auditor: point liveness, same-attempt continuity,
   attempt progress, same-phase retry rollover, phase transition, or terminal
   completion. It validates chronology, host/controller identity, the exact
   four-job dependent set, one live transfer worker, predecessor terminal
   shape, transfer scope, and zero-hour fields. Its output always keeps
   `checkpoint_promotion_authorized=false`; the recommended strict auditor must
   still pass independent policy ceilings. Sixteen focused tests cover all six
   routes and adversarial ambiguity. Local runs against the preserved real
   snapshots correctly routed the v1-to-v2 transition to the phase-transition
   auditor and the exhausted-v2 replacement to the rollover auditor. No OMAC
   query was made for those validations.
   A separate follower closes the local watcher-to-classifier handoff without
   expanding authority. It pins the watch configuration, latest authoritative
   snapshot, classifier source, and output path; waits only on the atomic local
   watch state; runs the classifier once after a successful capture; rejects
   nonzero hours or any promotion authorization; and supervises classifier
   timeout and signals. It has no SSH path and cannot invoke a strict auditor or
   checkpoint refresh. It rehashes the pinned classifier immediately before
   execution and applies the same pending-signal child-launch supervision as
   the watcher. Fourteen focused tests cover success, waiting, terminal
   watch states, hash drift, invalid classifier output, collisions, deadlines,
   locking, timeout, and signal cleanup. The sole
   `omac_liveness_follower` tmux session originally launched at
   `2026-07-22T02:31:30Z`. It resumed from the same pinned configuration as PID
   60170, using about 14.6 MiB RSS at the continuation capture. It observed
   watch attempt 2 in `waiting_to_retry` and is waiting locally through
   `2026-07-30T02:31:30Z`. The continuation audit records both live local
   processes, their hardened source hashes, the exact observed state hashes,
   and zero-hour accounting. No remote process was changed.
   A third local stage closes the classifier-to-strict-auditor handoff without
   adding remote or checkpoint authority. Its separate policy pins all six
   auditor source hashes, the controller ID, three stale records, v1/v2 manifest
   hashes, minimum attempt advance, and explicit ceilings: 200 hours between
   snapshots, four hours for current transfer activity, and 15 minutes for
   dependent heartbeats. The follower validates the upstream state and
   classification artifact, rehashes the policy and all auditor sources again
   immediately before execution, invokes exactly the selected auditor through
   Python with a 30-second timeout, and rejects nonzero hours, promotion flags,
   mismatched snapshots, or an incorrect completion claim. It cannot access
   OMAC or invoke checkpoint refresh. Twelve focused tests cover all six routes,
   post-wait source and policy mutation, invalid classification and auditor
   output, locking, timeout, interruption, and child cleanup. The full 788-test
   suite passes. The sole `omac_liveness_strict_audit_follower` tmux session
   launched at `2026-07-22T03:15:35Z` as PID 67030, using about 24 MiB RSS. It
   observed the classifier follower in `waiting_for_watch`, has no strict-audit
   output, and waits locally through `2026-07-30T03:15:35Z`.
   A fourth local stage seals a completed watch, classification, and strict
   audit into one immutable zero-hour cycle receipt. It cross-checks all three
   follower configuration hashes, snapshot and artifact hashes, transition
   kind, policy-selected audit version and status, controller identity, exact
   before/after inputs, completion semantics, and every no-promotion and
   zero-hour field. Even terminal completion produces only a review candidate;
   this stage cannot refresh the checkpoint or launch another cycle. Ten
   focused tests cover all six routes, post-wait policy drift, independent
   snapshot/classification/audit corruption, invalid authority and hours,
   terminal states, locking, signals, deadlines, and output collisions. The
   sole `omac_liveness_cycle_receipt_follower` tmux session launched at
   `2026-07-22T03:31:18Z` as PID 37345, using about 23 MiB RSS. It observed the
   watcher retry plus both downstream waiting states, has no receipt output,
   and waits locally through `2026-07-30T03:31:18Z`.
   T9 currently has about 1.5 TB used in total, an upper bound below omac's
   measured 3.4 TiB free space, so the complete preserved scope fits.
   The historical transfer-scope auditor uses three independent remote `find`
   calls and records only counted hours. Its v2 repository successor captures
   directories, regular files, and special entries through one NUL-delimited
   typed top-level scan. It quotes the remote source root, requires strict host
   key checking and server-alive bounds, imposes a subprocess deadline, rejects
   malformed, duplicate, nested, non-UTF-8, and out-of-root records, and writes
   output through a per-process atomic temporary. Scope evidence now states
   zero candidate, counted, and final-accepted hours explicitly. Seven tests,
   including a real local execution of the portable typed `find`, cover the
   command and fail-closed parser. The future post-transfer wrapper pins v2;
   neither source has replaced the active OMAC v1 chain.
2. Close executable contract gaps in rights-clear existing data, beginning
   with complete quality/music/noise ledgers and review tooling.
   `run_omac_post_transfer_audits.sh` waits for the serialized mirror,
   rechecks the frozen v5/v6 and publisher hashes, then runs a 25-row
   IndicVoices format pilot followed by the resumable 41,905-row basic signal
   audit. Basic signal evidence does not satisfy the music/noise or listening
   gates.
   The historical OMAC-staged wrapper is frozen at
   `fa55d9c9f23671454aa4e1095b4987788d424481cbcd02594b9def14c3da8ea6`.
   Its repository successor pins both auditor sources, both transfer
   manifests, the strict IndicVoices manifest, and all frozen v3/v5/v6
   artifacts before scope access. Scope, pilot, and full children expose live
   PID/phase heartbeats, forward termination signals, and are reaped before a
   terminal state is written. The full phase accepts progress only when the
   checkpoint is bound to the exact manifest and ledger prefix bytes/hash;
   malformed or nonzero-hour checkpoints are ignored without replacing the
   last valid progress. Final scope and quality summaries are validated against
   exact schemas and preserve zero candidate, counted, and accepted hours.
   Eight fake-runtime tests cover source-pin fail-closed behavior, shared-ledger
   pilot retry behavior, child
   failures, nonzero acceptance rejection, checkpoint preservation,
   heartbeats, and interruption cleanup. This future wrapper has not replaced
   the active OMAC copy or altered active post-transfer waiter PID 50662.
   The historical OMAC-staged basic signal builder trusts preexisting ledger
   IDs and writes its summary only after a run. Its repository successor
   validates every stored row against the full unique-ID manifest before any
   decode: manifest line and path, resolved mirror path, duration, expected
   format parameters, source byte/hash bindings, status/error structure,
   finite metrics, audio dimensions, and exact recomputed risk flags must all
   agree. Pilot-to-full promotion remains retry-stable even with the shared
   ledger. Atomic ledger and summary checkpoints bind exact ledger bytes/hash,
   selected and full coverage, invocation parameters, run state, and explicit
   zero candidate, counted, and accepted hours. Optional fail-fast mode
   persists the first row error before exiting. Seven new tests plus eight
   corruption subtests cover exact resume, pilot/full promotion, interrupted
   checkpoint survival, malformed rows, same-size source replacement,
   fail-fast persistence, and duplicate manifest rejection. This future source
   has not replaced deployed hash
   `ed35763ee49a60f38c7467ad713f22d18dfb3a9198e1cabda1744a77523838d2`
   or altered active post-transfer waiter PID 50662.
   The historical OMAC-staged `run_omac_queryable_reproduction_audit.sh`
   serializes behind that job and then runs the independent contract auditor
   against the pinned 791,762-row publisher reproduction. Its expected result
   is a valid package with exactly zero final-accepted hours, not a promotion.
   The repository successor additionally pins the auditor, its dynamically
   imported publisher, source policy, and both Parquet identities; enforces
   OMAC disk, memory-pressure, and competing-Python limits; supervises and
   reaps the low-priority audit child; and maintains a 60-second state
   heartbeat. Completion requires the exact auditor, publisher contract,
   final-quality policy, paths, hashes, 791,762 rows / 1,773.804584 hours, zero
   contract-complete and final rows, empty issue maps, a zero-depth scorecard,
   and explicit zero candidate, counted, and accepted hours. Five fake-runtime
   tests plus three source-pin subtests cover successful zero-hour evidence,
   pre-child source rejection, child failure, nonzero final accounting,
   heartbeat continuity, signal forwarding, and child cleanup. The future
   source has not replaced or reloaded active OMAC waiter PID 53853; rollout
   remains prohibited until an audited terminal chain boundary.
   The publisher and independent contract auditor now enforce
   `tts_final_quality_v1` for every proposed final row. The policy uses the
   existing 10 dB SNR floor, AST music/noise thresholds, and basic-signal
   clipping/silence thresholds; boundary semantics are tested explicitly.
   The frozen publisher reproduction predates this enforcement and contains
   zero final rows. The central checkpoint therefore exposes
   `final_quality_policy_enforced=false` as a blocker until a separately staged
   reproduction records the new validation; no historical output hash is
   relabeled or treated as proof of the new gate.
   Historical `build_audio_quality_contract_ledger.py` v1 supplies the
   metadata-only row join between the source manifest,
   `audio_manifest_quality_v1`, and the pinned AST ledger. Its v2 repository
   successor requires exact expected hashes for all three inputs and rehashes
   them after row validation. Every manifest row must carry a safe relative
   audio path, consistent aliases, positive bytes, and lowercase SHA-256. The
   basic ledger must bind that identity to its computed file bytes/hash,
   physical manifest line, absolute resolved path, expected format, sample
   arithmetic, timestamp, and exactly recomputed risk flags. AST evidence must
   agree on manifest line, resolved path, duration, format, expected window
   count, pinned model/scoring parameters, max/mean score ordering, and heavy
   flags. Output rows retain the manifest audio identity; the summary binds the
   exact output bytes/hash and declares each cross-ledger identity check. It
   still emits no review, acceptance, or final-accepted field, and a limited
   run remains `pilot_complete_not_full_coverage`. Twenty focused tests with
   adversarial identity and AST subtests cover policy boundaries, unpinned or
   changing inputs, and malformed evidence. No complete AST ledger exists yet,
   so this is readiness evidence only and no accepted hours were fabricated.
   The separate `audit_audio_manifest_ast.py` scorer pins
   `MIT/ast-finetuned-audioset-10-10-0.4593` at model revision
   `f826b80d28226b62986cc218e5cec390b1096902`, uses sigmoid multi-label scores
   over overlapping windows, and persists every missing or inference-failed
   row. The historical OMAC-staged AST pilot waits for both existing audit jobs,
   reruns disk, memory-pressure, and competing-process checks, and then executes
   only 25 rows on CPU at nice level 19 and batch size one. Its repository
   successor additionally pins the exact manifest and hardened scorer hashes,
   requests atomic fail-fast checkpoints, supervises and reaps the model child,
   keeps a 60-second heartbeat, and validates exact coverage, ledger bytes/hash,
   model, activation, parameters, status counts, and zero-hour accounting. Five
   fake-runtime tests cover successful routing evidence, source-pin rejection,
   child failure, nonzero-accounting rejection, heartbeat continuity, and signal
   cleanup. Exact `uv` runtime pins remain Torch 2.7.1, Transformers 4.53.2,
   SciPy 1.16.0, SoundFile 0.13.1, and NumPy 2.3.1. The future pilot source was
   not deployed into the active waiter. Pilot scores route review and count zero
   hours.
   The resumability-hardened scorer source validates every existing ledger row
   before constructing the model: selected-manifest membership and line,
   unique ID, raw audio path, scorer/model/activation/parameter pins, positive
   format metadata, finite bounded scores, and heavy-flag consistency must all
   agree. Non-`ok` resume rows fail closed. It writes an atomic progress summary
   at a configurable interval, preserving the last checkpoint across process
   interruption, records the exact ledger byte boundary and hash represented by
   each summary, and can persist the first row error before exiting. Five new
   fake-scorer tests cover exact resume, three corrupt-row classes, duplicate
   manifest IDs, interrupted checkpoint survival, and fail-fast row errors.
   This revision is not deployed to the active OMAC pilot; deployment remains
   coupled to the same audited chain boundary as the future full runner.
   Historical strict-package audits proved 41,905 unique PCM hashes but retained
   only aggregate counts. The OMAC-staged fingerprint waiter serializes behind
   the AST pilot, runs a retry-stable 25-row pilot, and then persists all 41,905
   row-level `pcm-sha256:` fingerprints. Its repository successor validates every
   resumed row against the exact selected manifest row, path, status, PCM hash,
   dimensions, byte arithmetic, duration, and manifest limit before any decode.
   Each atomic ledger checkpoint now has an atomic summary carrying exact ledger
   bytes/hash, row coverage, run state, fingerprinted hours, and explicit zero
   candidate, counted, and accepted hours. The future runner pins both source and
   manifest hashes, supervises and reaps pilot/full children, maintains a
   60-second heartbeat, caches validated summaries, and reports rows/percent only
   after the complete manifest, ledger, format, uniqueness, and zero-hour contract
   passes. Six builder tests with six corruption subtests and five fake-runtime
   runner tests cover exact resume, interrupted checkpoints, child failure,
   progress preservation, malformed/stale evidence, and signal cleanup.
   Fingerprints close exact identity only and still count zero hours. Neither
   hardened source was deployed into the active historical OMAC waiter; rollout
   remains deferred to an audited terminal chain boundary.
   `run_omac_indicvoices_ast_full_quality.sh` is prepared for the next terminal
   chain boundary. It waits behind the fingerprint audit, verifies the pilot,
   basic-signal, manifest, scorer, and bridge contracts and hashes, reruns OMAC
   disk, memory-pressure, and competing-process checks, then resumes all 41,905
   AST rows on CPU at nice level 19 before invoking the metadata-only quality
   bridge. Full AST uses 100-row atomic summaries and exits after persisting the
   first failed row. A 60-second state heartbeat remains current during each
   child. During AST it publishes rows, expected rows, percent, and scored hours
   only after canonical-path, manifest, model, parameter, coverage, zero-hour,
   and hash-bound ledger-prefix checks pass. This allows the append-only scorer
   to continue beyond its last checkpoint without invalidating that checkpoint;
   each unchanged summary is cached after validation rather than rehashing the
   growing ledger every minute. Malformed, stale, mismatched, or nonzero-accounting
   checkpoints are explicitly ignored without replacing the last validated
   progress. Termination signals are
   forwarded and the child is reaped before an interrupted state is recorded.
   Its final bridge gate now pins v2, reconciles all basic/AST/contract row
   counts and evaluated hours, verifies the canonical contract-ledger path,
   bytes, and SHA-256, and requires the exact audio-identity binding declaration
   before completion. Machine quality evidence remains zero-hour routing data.
   Six fake-runtime integration tests prove successful zero-hour completion,
   pinned-source rejection, child-failure terminalization, validated partial
   progress, adversarial checkpoint rejection, heartbeat continuity, and signal
   cleanup. This runner has not been deployed or launched: adding a fifth waiter
   during the active transfer would change the accepted four-job liveness
   contract. Deployment is allowed only after a terminal transfer, audited
   rollover, or audited phase transition establishes a new chain boundary.
3. Keep human listening and owner policy decisions explicit; continue other
   work while those decisions are open. The deterministic stratified pack has
   160 rows / 0.413058 hours and the severe machine-risk pack has 160 rows /
   0.349727 hours. Both contain all 160 audio files with ready local review UIs,
   but both label summaries record 0 labeled and 160 unlabeled rows. These are
   review opportunities, not acceptance evidence, and no labels may be inferred
   from the machine scores. Completing the 320 pilot labels measures yield only;
   it does not assign `human_pass` to unsampled rows. Each proposed final row
   still requires its own provenance-bearing review ledger entry.
   `convert_review_export_to_listening_ledger.py` converts a completed local UI
   export only when the operator supplies a reviewer pseudonym, timezone-aware
   review timestamp, hash-pinned protocol, and expected SHA-256 values for both
   the export and its source review sheet. It requires exact row/order agreement,
   rejects partial or ambiguous labels and duplicate IDs, requires exact JSON
   boolean `full_playback_confirmed: true` for every row, and emits immutable,
   deterministic review IDs. The optional TTS-suitability label becomes a
   decision gate whenever the export contains it. Importing evidence still
   counts zero hours until every independent publication gate passes.
4. Build a prior-disjoint, rights-first acquisition queue, prioritizing female
   solo narrators, recurring hosts, and voices capable of 10/20/50-hour depth.
   OpenSLR43 and OpenSLR143 are closed as fully transcript-overlapping the Pujan
   source already in v6. FLEURS Nepali is also closed at zero additive hours:
   its 4,363 pinned metadata rows / 14.509983 hours all match unique Pujan source
   filenames, frame counts, and sample rates. Canonical FLEURS audio remains
   unretrieved, so this is source-identity and format evidence rather than PCM
   equality. The official Common Voice 26.0 Nepali page is pinned, but archive
   retrieval and overlap remain pending an MDC API key and explicit terms
   acceptance on an authorized host. Rasa Nepali is pinned at 55.10 source-card
   hours across 31,255 utterances and two source speaker lanes, but its 64
   Parquet shards remain unretrieved: omac must be authorized directly through
   the Hugging Face gate before a one-shard pilot. These public sources are far
   too small to replace a rights-cleared collection or licensing program for
   the 10,000-hour target.
   `run_omac_rasa_pilot.sh` enforces that boundary: it runs only on omac,
   requires the k2 mirror to be verified complete and authorization already
   present on omac, selects exactly `Nepali/test-00000-of-00007.parquet`, and
   caps retrieval at 250,000,000 bytes. The selected shard is pinned at
   247,713,348 bytes with LFS SHA-256
   `f8e22cc654a5eae9f44e647eea7512ed7de69175edf13d16f828ab04ea9d1d02`.
   The separate acquisition queue tracks program-scale licensing leads without
   treating their claims as public corpus opportunity. Its first lead is the
   paired InfoBay call-center offering. Both pinned cards claim 235,410 Nepali
   hours, but the repositories contain only three single-channel and six
   dual-channel sample WAVs. The two claims must not be summed until vendor
   manifests and recording fingerprints establish cross-listing identity.
   Queue v2 adds three first-party procurement cards without counting them:
   Defined.ai claims 117,652 hours of non-simulated 8 kHz call-center speech,
   LDC-IL claims 43:04:23 of sentence-aligned read speech from 346 speakers
   including 187 women, and Pangeanic claims 23 transcribed hours with speaker
   metadata plus custom collection capability. Cross-vendor identity is
   unresolved, all four leads remain `permission_required`, no payload has been
   retrieved, and claimed hours are not summed.
   Defined.ai's generic DLA expressly permits commercial models trained,
   tested, or benchmarked on licensed data but prohibits recognizable
   contributor outputs, explicitly naming recognizable TTS voices. A
   dataset-specific Exhibit A, privacy/consent evidence, and a written
   recognizability test protocol are therefore required before this lead can
   move beyond `permission_required`.
   Before requesting any payload, require the JSONL contract in
   `VENDOR_NO_AUDIO_MANIFEST.md` and pass
   `audit_vendor_no_audio_manifest.py`. This permits bounded-sample diligence
   only; it still contributes zero candidate or accepted hours. The draft
   `NEPALI_TTS_VENDOR_RFI.md` converts these requirements into one common
   no-audio-first request with lead-specific addenda. It has not been sent and
   does not authorize a purchase, license acceptance, or transfer.
5. Run small end-to-end pilots on `omac` before scaling any source.
   The commissioned route plans 12,500 gross hours across 385 speakers to
   target 10,000 accepted hours. Its 80% yield is an unmeasured reserve, not a
   claim: recalibrate after a 10-speaker / 20-hour pilot and a 40-speaker /
   400-hour pilot. Production lots are capped at 250 gross hours and stop when
   any rights, duplicate, orphan, quality, review, storage, or benchmark gate
   regresses. The projected accepted mix is 20 anchors at 75 hours, 80 core
   speakers at 35 hours, and 285 standard speakers at 20 hours; 193 planned
   female speakers include 10 anchors. Planned and contracted hours count zero.
   Every recorded pilot lot must first pass the metadata-only contract in
   `COMMISSIONED_INTAKE_MANIFEST.md` using
   `audit_commissioned_intake_manifest.py`. This gate verifies recording,
   prompt, release, privacy, and provenance references but deliberately reports
   zero candidate and accepted hours until physical objects and all downstream
   acceptance gates pass.
   Intake now also resolves each speaker and release against an exact
   SHA-pinned no-PII rights ledger. That ledger requires an executed release,
   adult/compensation/withdrawal/privacy references, post-execution legal
   review, and explicit authorization for recording, training, TTS and
   synthetic voice, derivatives, evaluation, retention, commercial use, and
   distribution when the rights state is redistributable.
   Before any recording assignment, the prompt set must independently pass
   `audit_commissioned_prompt_manifest.py` under
   `COMMISSIONED_PROMPT_MANIFEST.md`. This gate verifies exact and normalized
   text hashes, source and rights references, provenance-bearing
   Nepali/PII/content human reviews, duration bounds, and split-group isolation.
   Prompt estimates and recording assignments remain planning opportunity and
   count zero hours.
   The separate `nepali_prompt_source_queue_v1.json` keeps all four currently
   examined text routes at zero eligible prompt hours. Nepal Copyright Act
   Section 40 makes government-prepared works permission-required; the narrower
   Section 4 exclusions for court judgments, administrative decisions, and
   traditional expressions do not close source-term, privacy, cultural, or
   item-classification gaps. Commissioned owned text remains the primary route,
   but also stays permission-required until its authoring and rights assignment
   are executed.
   The audited hierarchical assignment plan requires 93.75 unique gross prompt
   hours rather than 12,500 unique text hours: a 25-hour base tier is assigned
   to all 385 speakers, an 18.75-hour extension to 100 core and anchor speakers,
   and a 50-hour extension to 20 anchors. This reconciles exactly to 12,500
   planned gross speaker-hours while preserving prompt-group and benchmark
   speaker split isolation. Both figures remain zero-count planning quantities.
   `NEPALI_PROMPT_AUTHOR_RFI.md` turns that plan into a no-text-first phased
   procurement request. It requires authorship and source disclosure, explicit
   TTS/synthetic-voice and commercial rights, human review provenance, split
   isolation, and a two-hour prompt pilot before any larger authoring phase. It
   has not been sent and does not authorize a contract or delivery.
   `nepali_tts_external_action_queue_v1.json` separately records eight open
   credential, procurement, legal, budget, contracting, and staffing actions.
   Its passed r4 audit proves only registry structure, dependency integrity, and
   ten evidence hashes. `NEPALI_LISTENING_REVIEWER_RFI.md` makes the staffing
   action executable without sending audio or personal data. It now requires
   matching immutable assignment-summary and review-UI-registry hashes and the
   active export-registry/assembler/auditor chain. Registry v2 must enforce a
   20-playback-hour ceiling for the first pilot and record the actual assigned
   workload; the staffing action requires both values and a passing independent
   handoff-audit hash as completion evidence. The audit still does not authorize
   release. The legacy one-file converter is explicitly not the production
   assignment path. The RFI has not been sent; all eight actions remain
   unresolved and count zero hours.
   `audit_external_action_completion_evidence.py` makes the first owner handoff
   executable without moving restricted payloads into the repository. Auditor
   v1 binds one completion record to the exact passing queue and all queue
   evidence, accepts only the six currently dependency-free actions, requires
   exact action-specific fields, digest-only restricted custody references,
   and a separate reviewer role, and rejects credential-like values, sensitive
   keys, future review claims, broader authorization scope, unbound hashes,
   invalid staffing limits, and both dependent contracts. It rehashes the queue,
   queue evidence, record, pins, and sources before and immediately before
   atomic publication. Nine focused tests and 37 subtests cover all six action
   shapes, dependency gates, field types, chronology, custody, review, sensitive
   data, stale evidence, collisions, locks, and interruption. The full suite
   passes 976 tests and 481 subtests in 79.04 seconds. A passing report only
   marks the non-sensitive package ready for an owner-controlled queue revision;
   it does not close an action, machine-verify external facts, start dependent
   work, or count hours. No production completion record was supplied.
   `build_external_action_completion_input_template.py` makes the owner input
   shape explicit for every open action without asserting that any action
   happened. Template builder v1 derives exact field order, value types,
   action-specific constraints, custody access class, review requirements, and
   dependency status from the pinned queue and completion contract. Its fillable
   construction skeleton leaves every external value null or empty and fixes
   completion, action-performance, automatic-closure, and builder-readiness
   flags false. Seven focused tests and 16 subtests cover all eight open action
   rows, dependency-free versus blocked states, boolean/list/hash/timestamp/
   numeric constraints, custody and review requirements, unknown actions, queue
   evidence drift, stale pins, collisions, locks, races, and interruption. The
   full suite passes 1,010 tests and 587 subtests in 76.255 seconds. Templates
   count zero hours and cannot be used as completion evidence until owners fill
   them from a real external action and independent review. No production
   template was created.
   `build_external_action_completion_input_packet.py` removes the eight-command
   owner-handoff step while preserving the draft-only boundary. Packet builder
   v1 atomically publishes one manifest and eight SHA-256-inventoried templates
   in queue order, separates six currently evidence-intake-eligible actions from
   two dependency-blocked contracts, and rechecks queue, evidence, sources, and
   template safety before directory publication. Seven focused tests and 19
   subtests cover all action fields and ordering, eligible/blocked inventory,
   missing, altered, and re-hashed template detection, invalid IDs, stale hashes,
   queue-evidence drift, collisions, locks, publication races, and interruption.
   The full suite passes 1,017 tests and 606 subtests in 83.976 seconds. Every
   packet and template external value remains absent, all completion/action/
   closure flags remain false, and hours remain zero. No production packet was
   created.
   `build_external_action_completion_evidence.py` removes copied queue identity
   fields from that intake. Builder v1 accepts only the externally supplied
   non-sensitive action ID, event values, timestamps, digest-only custody
   references, and independent review; derives owner role, action class, and
   prior status from the exact pinned queue; and validates both staged and
   detached candidates through the independent completion contract. Nine
   focused tests and 32 subtests cover all six dependency-free action shapes,
   both dependent-action gates, field and scope mismatches, sensitive values,
   custody and review constraints, queue-evidence drift, stale source pins,
   collisions, locks, publication races, and interruption. The full suite
   passes 1,003 tests and 571 subtests in 75.579 seconds. The builder never
   invents completion facts, does not substantively verify restricted evidence,
   does not close actions, and counts zero hours. No production construction
   input or completion record was supplied.
   `build_external_action_completion_evidence_packet.py` removes the repeated
   per-record construction step when multiple owners return filled inputs.
   Packet builder v1 accepts a nonempty SHA-256-inventoried input manifest whose
   unique action IDs must preserve prior-queue order, rejects unresolved
   dependencies, derives every standard completion record, and replays the
   independent completion contract before atomic directory publication. Its
   standalone verifier reopens the input manifest, queue, queue evidence,
   source registry, every filled input, and the exact packet file inventory.
   Eight focused tests and 24 subtests cover all six currently eligible action
   shapes, downstream independent audit compatibility, order, identity,
   duplicate, dependency, field, sensitive-data, stale-hash, boolean-hour,
   extra-file, collision, lock, race, and interruption failures. Packet records
   are ready only for the existing independent audit; the packet itself cannot
   authorize queue revision, close actions, verify restricted external facts,
   or count hours. The full suite passes 1,025 tests and 630 subtests in 77.204
   seconds. No production input manifest or evidence packet was created.
   `audit_external_action_completion_evidence_packet.py` removes the repeated
   per-record audit invocation without introducing a second completion-report
   format. Auditor v1 replays the source-pinned completion packet, queue, queue
   evidence, every record, and the standard completion-auditor registry; emits
   one standard audit per action; atomically publishes an exact hash inventory;
   and then replays each final absolute-path report through the existing queue-
   revision auditor. A post-publication replay failure rolls back the complete
   new directory before lock release. Eight focused tests and 17 subtests cover
   all six eligible action shapes, direct queue-revision compatibility, stale
   packet and source identities, missing, altered, re-hashed, extra, and path-
   changed reports, protected roots, collisions, locks, publication races,
   interruption, and post-publication rollback. A passing packet is ready for
   owner-controlled revision intake only; it does not authorize a revision,
   close actions, verify restricted external facts, or count hours. No
   production audit packet was created. The full suite passes 1,033 tests and
   647 subtests in 75.893 seconds.
   `build_external_action_queue_revision_authorization_template.py` removes the
   manual ordering and envelope-shape step between a passing aggregate audit
   packet and owner review. Builder v1 replays the packet, queue, queue evidence,
   and exact eight-source pin chain; derives the prior queue and lexicographically
   sorted standard completion-audit references; and atomically publishes a
   draft skeleton with all owner-supplied values absent and both owner decision
   booleans false. The separate owner authorization must fill exactly six fields
   before the existing revision builder can accept it. Eight focused tests and
   14 subtests cover all six eligible action shapes, revision-builder
   compatibility, sorting, exact owner-fill requirements, stale inputs, source
   drift, sensitive and boolean-hour tampering, protected outputs, locks,
   publication races, interruption, and rollback. The template authorizes no
   revision, replaces no queue, closes no action, verifies no restricted external
   fact, and counts no hours. No production template or authorization was created.
   The full suite passes 1,041 tests and 661 subtests in 80.289 seconds.
   `audit_external_action_queue_revision.py` closes the next machine-checkable
   owner handoff without changing the authoritative queue. Auditor v1 replays
   every claimed completion audit against its completion record, source pins,
   exact prior queue, and queue evidence; requires sorted unique completed IDs,
   the exact prior-order open partition, current program-operations-owner
   authorization, and zero-hour accounting; and removes from remaining
   dependency lists only IDs backed by those audited completions. All other
   action fields and unresolved dependencies must remain exact. It rehashes the
   full chain before and immediately before atomic publication. Nine focused
   tests and 32 subtests cover single and multiple completions, a replacement
   queue accepted by the existing queue auditor, unauthorized dependency edits,
   altered partitions, forged re-signed completion reports, stale underlying
   evidence, authorization chronology, collisions, locks, races, and
   interruption. The full suite passes 985 tests and 513 subtests in 85.153
   seconds. A passing report authorizes only a manual replacement that must
   independently pass the queue auditor; it does not write the queue, close an
   action automatically, verify restricted external facts, start dependent
   work, or count hours. No production revision was supplied, all eight actions
   remain open, and the authoritative final accepted total remains 0.0 hours.
   `build_external_action_queue_revision.py` removes hand-authored partition
   risk from that owner handoff. Builder v1 accepts a hash-pinned non-sensitive
   construction-authorization envelope containing only the revision identity,
   exact prior queue, sorted completion-audit set, owner authorization, and
   zero-hour controls. It derives the full open-action partition in prior order,
   removes only audited completed IDs from dependency lists, preserves every
   other field, and requires the independent revision auditor to accept the
   staged and detached candidates before atomic publication. Nine focused tests
   and 26 subtests cover independently auditable output, a replacement queue
   accepted by the original queue auditor, authorization identity and timing,
   sorted and unique completion sets, re-signed audit forgery, stale underlying
   records, source drift, collisions, locks, publication races, and interruption.
   The full suite passes 994 tests and 539 subtests in 76.127 seconds. The builder
   does not create owner authorization, replace the queue, close actions, start
   dependent work, verify restricted external facts, or count hours. No
   production authorization envelope or revision was supplied.
   `build_external_action_queue_replacement_candidate.py` removes the remaining
   hand-authored queue projection after a revision passes independent audit.
   Builder v1 replays the revision audit, owner-authorized revision, every
   completion and queue evidence record, the revision-auditor pins, and its own
   four-source registry; derives the exact replacement queue; and requires the
   original queue auditor to accept it at staged, detached, and final paths. It
   atomically publishes only `manifest.json` and `replacement_queue.json`, with
   exact hash and path bindings, and rolls the packet back after any final-path
   failure. Nine focused tests and 24 subtests cover the full six-action first
   wave, dependency-safe one- and multi-action partitions, forged re-signed
   audit reports, stale underlying evidence and sources, altered, extra, and
   symlinked packet files, protected outputs, collisions, locks, races,
   interruption, and post-publication rollback. The packet does not replace the
   authoritative queue, close actions automatically, start dependent work,
   verify restricted external facts, or count hours. No production revision
   audit or replacement packet was supplied.
   The full suite passes 1,050 tests and 685 subtests in 81.921 seconds.
   `audit_external_action_queue_replacement_candidate.py` adds the independent
   acceptance boundary before controlled replacement. Auditor v1 reopens the
   final two-file packet, requires its builder pins to equal the current
   auditor-pinned source chain, replays the owner-authorized revision audit and
   all underlying completion evidence, and reruns the original queue auditor on
   the exact replacement file. Its atomically published report binds the packet,
   prior queue, replacement queue, owner authorization reference, action
   partition, and five-source registry while leaving automatic mutation false.
   Eight focused tests and 24 subtests cover the full six-action first wave,
   forged re-signed manifests, stale packet, queue, revision, completion, and
   source evidence, report tampering, protected outputs, collisions, locks,
   races, interruption, and post-publication rollback. A passing report readies
   only the exact candidate for a separate controlled manual replacement; it
   does not replace the authoritative queue, close actions, start dependent
   work, verify restricted external facts, or count hours. No production packet
   or candidate audit was supplied.
6. Publish only through `queryable_corpus_publisher_v3`, stage separately, and
   prove frozen-column preservation and fingerprint uniqueness. Run
   `audit_queryable_corpus_contract.py` against the pinned output hashes before
   counting any hours; it must reconcile every final speaker ID and accepted
   hour against the speaker index with zero contract issues.
   `build_queryable_audio_source_map.py` removes the hand-authored source-map
   boundary. It joins final segment IDs to a hash-pinned
   `tts_final_quality_v1` ledger in a disk-backed index, requires one clean
   quality-pass row per final ID, reconciles sample rate and channel count,
   requires canonical resolved paths beneath the declared source root, rejects
   malformed or inconsistent SHA-256 and byte claims, detects changed inputs,
   and publishes an immutable four-field source map and summary. Ten focused
   tests include the full source-map-to-stager-to-ledger-to-independent-auditor
   chain and adversarial quality, path, scalar, coverage, pin, and collision
   cases. Construction reads no audio, runs at production scale only on the
   remote data volume, and counts zero hours.
   `stage_queryable_audio_objects.py` consumes that generated map to close the
   boundary between logical final references and the staged object root. It
   requires an
   exact four-field, hash-pinned source map, indexes final and source rows in
   SQLite, rejects missing, orphan, duplicate, unsafe, symlinked, unsupported,
   or inconsistently claimed sources, streams encoded bytes without decoding,
   verifies source identity before and after copying, and publishes one
   content-addressed package by directory rename only after every check passes.
   Twelve focused stager tests cover the full stager-to-builder-to-independent-
   auditor path plus shared and empty packages, bad bytes and pins, malformed
   scalars, source-map schema drift, unsafe paths, symlinks, unsupported formats,
   coverage failures, and output collisions. The 29-test combined object
   boundary passes. Production staging is remote-only and counts zero hours.
   `build_queryable_audio_object_ledger.py` now supplies the missing deterministic
   packaging step between final rows and the physical object audit. It streams
   the published Parquet and a hash-pinned four-field reference-to-object map
   into a disk-backed SQLite index, requires exact final-reference and staged-root
   coverage, requires each mapped object's prior SHA-256 and encoded size,
   rejects unsafe paths, symlinks, duplicate references, inconsistent shared
   claims, wrong objects, missing or unledgered files, hashes each shared object
   once, detects input changes, and publishes immutable ledger and summary files.
   Nine focused tests cover a ledger accepted by the independent auditor,
   shared and empty packages,
   missing/orphan/duplicate references, unsafe paths, symlinks, disk drift,
   wrong hash/size claims, input pins, and output collisions. Construction
   reports zero candidate, counted, and accepted hours and full-scale execution
   is remote-only. Then run
   `audit_queryable_audio_objects.py` against a pinned accepted-object ledger
   and dedicated object root with full content hashing; unresolved references,
   unused ledger entries, and unledgered disk objects must all be zero. The
   independent auditor now also rejects uppercase digests and requires exact
   JSON integers for object sizes, sample rates, and channel counts; booleans
   and floating-point values cannot pass by coercion. Eight focused auditor
   tests and nine builder tests cover the combined boundary.
   `audit_queryable_audio_packaging_chain.py` now independently rehashes and
   cross-binds the pinned quality ledger, source-map summary and map, staged
   package summary and object map, object-ledger summary and ledger, full-hash
   object audit, and all four producer/auditor sources. It requires exact path,
   hash, version, policy, readiness, row-count, unique-object, and encoded-byte
   continuity across the entire packaging chain, rejects unsafe staged-package
   paths, and performs a closing rehash before emitting its own source-bound
   zero-hour report. Eight focused tests cover a real synthetic one-object
   chain, an empty final package, changed artifacts, re-signed summaries,
   producer-source substitution, unsafe paths, incomplete object hashing, and
   cross-stage object/byte mismatches. The v4 aggregate receipt and checkpoint
   validator now independently consume this report and rehash its complete
   nested evidence set. `run_queryable_audio_packaging.py` provides the
   production operator boundary for those stages. It invokes the shared 32 GiB
   heavy-worker guard before reading inputs, requires exact hashes for the
   segment index, quality ledger, source-pin manifest, itself, and all five
   component sources, and creates the source map, staged package, object ledger,
   full-hash object audit, and packaging-chain audit under one exclusive output
   lock. Existing outputs and locks fail closed; changed inputs or sources are
   rejected; any failed or interrupted stage removes the partial output tree;
   and only a complete run emits a final summary that rehashes every artifact
   and source. Seven focused tests cover the real byte-sized chain, an empty
   package, early host rejection, changed pins and inputs, output and lock
   collisions, partial-output cleanup, and the checked-in source-pin registry.
   Full-scale use is remote-only and runner completion counts zero hours.
   `build_queryable_listening_assignments.py` removes the ad hoc review-export
   boundary. It consumes the fully rehashed packaging summary, a hash-pinned
   pseudonymous reviewer roster, protocol artifact, and two-source executable
   registry; indexes the accepted-object ledger and final Parquet rows in
   SQLite; and assigns a distinct active reviewer to every required pass using
   deterministic hash ranking. It copies and decodes no audio. The immutable
   output contains a full assignment JSONL ledger, one converter-compatible TSV
   source sheet per reviewer, and a source-bound zero-hour summary. Eight
   focused tests cover a real two-object/two-pass package, deterministic output,
   duplicate and insufficient rosters, changed inputs and sources, early host
   rejection, output and lock collisions, and interrupted-output cleanup.
   Production-scale construction is remote-only and does not replace completed
   human review.
   `build_queryable_listening_review_ui.py` turns one verified reviewer sheet
   into transactional bounded HTML shards without copying or decoding audio.
   It rehashes the complete assignment evidence chain, selected sheet, protocol,
   and three-source registry; rejects prefilled decisions, changed inputs,
   noncanonical audio paths, protocol drift, existing outputs, and stale locks;
   and emits a source-bound zero-hour summary. Deterministic greedy sharding
   preserves global review indexes while bounding each page by both row count
   and assigned playback hours; outputs use `review-00001.html` and matching
   `<reviewer_id>.part-00001.jsonl` names. The browser locks all labels until
   full normal-speed playback completes, invalidates confirmation and its
   timestamp after seeking or a rate change, and exports only the assembler's
   exact ordered JSONL schema after every decision is final. Every row carries
   the assigned reviewer ID and its own timezone-aware decision timestamp. Eight
   focused tests cover source binding, deterministic shard boundaries, exact
   export code, script-injection escaping, malformed sheets, output safety, and
   cleanup. Playwright verification at 1440x900 and 390x844 additionally proves
   the pre-playback lock, blocked premature export, normal-playback unlock,
   exact shard download, isolated shard state, seek/rate invalidation, and
   responsive layout on synthetic clips. Production UI construction remains
   remote-only.
   `build_queryable_listening_review_ui_registry.py` closes the multi-reviewer
   handoff boundary. Registry v2 derives every reviewer with a nonempty sheet
   from the fully rehashed assignment summary, requires exactly one non-symlink
   reviewer directory for each and none for empty reviewers, and validates every UI
   summary, bounded contiguous shard range, assigned-hour claim, HTML hash, and
   expected export filename against UI-builder v3. It also requires exact
   top-level and nested file coverage, rehashes the complete assignment, source,
   summary, and HTML evidence at close, and publishes one deterministic
   `queryable_listening_review_ui_registry_v2` file transactionally. It requires
   a positive finite assigned-playback-hour ceiling, records actual workload
   across every requested pass, and fails before publication when that workload
   exceeds the approved limit. Fifteen focused tests and 32 subtests cover a
   real two-shard handoff, deterministic output, empty reviewers, the enforced
   ceiling, invalid scalar limits, missing and extra paths, changed identity,
   ranges, export names, HTML, source pins, output and lock collisions, and
   interrupted cleanup. The 189-test integrated review chain and full 874-test
   repository suite pass. The immutable registry identifies what was handed to
   reviewers; it does not attest completion and counts zero hours. Production
   registry construction remains remote-only.
   `audit_queryable_listening_review_handoff.py` independently closes the
   registry-to-release boundary without calling registry-builder validation
   code. It requires exact assignment and registry-summary hashes plus the
   approved playback-hour ceiling; rehashes the assignment ledger, nested
   inputs and sources, reviewer sheets, both source-pin registries, UI and
   registry summaries, and every HTML shard; cross-binds assignment protocol
   identity; independently reconciles reviewer, row, shard, and assigned-hour
   totals; and repeats file and directory coverage checks before atomically
   publishing a zero-hour report. Seven focused tests and 13 subtests cover a
   real registry-v2 handoff, mismatched and invalid ceilings, nested evidence
   and HTML changes, added files, re-signed aggregate claims, substituted paths,
   stale source pins, output and lock collisions, and interrupted publication.
   The expanded review chain passes 199 tests and 165 subtests, and the full
   repository suite passes 884 tests and 300 subtests. A passing handoff audit
   proves integrity and cap compliance only; it neither authorizes release nor
   attests completed review. Production auditing remains remote-only.
   `audit_queryable_listening_review_progress.py` makes week-scale human review
   observable without changing the all-or-nothing acceptance boundary. It
   rehashes the complete assignment evidence and a six-source executable
   registry, requires the exact passing handoff-audit hash, reopens its UI
   registry v2, and indexes every reviewer sheet in SQLite. An empty export
   directory or any subset of the registered shards is valid, including
   out-of-order returns, but each submitted filename, row count, and review-index
   interval must match its registered partition. Every row must also match its
   exact assignment index, segment, and reviewer and carry full-playback
   confirmation, decisive labels, and a timezone-aware timestamp. Recombined,
   renamed, overlapping, reordered, unregistered, failed-handoff, and
   stale-handoff evidence fails closed; full-sealer readiness requires every
   registered shard. Nineteen focused tests and 33 subtests cover these paths.
   The integrated queryable-review chain passes 119 tests and 131 subtests, and
   the full repository suite passes 889 tests and 304 subtests in 72.01 seconds.
   Completed assigned-audio hours are workload only; candidate, counted, and
   final-accepted hours remain zero. Production scans are remote-only.
   `audit_queryable_listening_review_progress_continuity.py` closes the
   week-scale history boundary between immutable progress snapshots. It
   independently validates both v2 reports and their seven-source executable
   registry, rehashes every exposed assignment, handoff, registry, source, and
   returned-shard artifact, and requires chronological reports under one
   unchanged assignment and handoff identity. Previously submitted shard
   records and bytes cannot disappear or change; global and per-reviewer rows,
   assigned-audio workload, part sets, completion, and sealer readiness can
   only advance. A valid no-progress interval is permitted. Eighteen focused
   tests and 27 subtests cover partial, unchanged, and complete transitions;
   chronological reversal; prior-part removal and mutation; changed shard
   bytes; handoff substitution; stale hashes and pins; collisions, locks, and
   interrupted publication. The expanded integrated review chain passes 137
   tests and 158 subtests, and the full repository suite passes 907 tests and
   331 subtests in 69.89 seconds. Continuity evidence is transactional,
   remote-only in production, and always counts zero corpus hours.
   `audit_queryable_listening_review_progress_chain.py` closes the remaining
   wrong-predecessor, gap, and fork boundary across the whole week-scale
   history. A hash-pinned manifest registers contiguous numbered progress
   reports and every adjacent continuity receipt inside one otherwise empty
   history directory. The auditor requires exact regular-file coverage,
   validates every v2 progress report and v1 continuity receipt against an
   eight-source executable registry, independently replays every adjacent
   monotonic comparison, and rehashes all nested evidence again before atomic
   publication outside the history directory. Nineteen focused tests and 30
   subtests cover a real not-started-to-partial-to-complete chain, a single
   initial cycle, numbering gaps, extra fork files, directories, unsafe output,
   sequence/path substitution, a forged first link, wrong predecessors,
   altered receipt metrics, report rollback, stale hashes and pins, locks, and
   interruption. The expanded integrated review chain passes 156 tests and 188
   subtests, and the full repository suite passes 926 tests and 361 subtests in
   73.62 seconds. Chain evidence remains zero-hour and production runs remain
   remote-only.
   `build_queryable_listening_review_progress_chain_manifest.py` removes the
   remaining hand-authored history-manifest step. Builder v1 accepts only exact
   contiguous progress names and adjacent continuity names in one otherwise
   empty regular-file directory, validates every v2 progress report and v1
   continuity receipt against a nine-source executable registry, cross-binds
   each predecessor and successor, and rehashes all nested evidence at close.
   It atomically publishes deterministic `chain_manifest.json` bytes plus a
   source-bound zero-hour summary outside the history root. Eight focused tests
   and 14 subtests cover a real generated manifest accepted by the independent
   chain auditor, deterministic rebuilding, a single initial cycle, gaps,
   missing links, extras, directories, symlinks, report and receipt
   substitution, stale pins, unsafe output, collisions, locks, and interrupted
   publication. The full repository suite passes 931 tests and 375 subtests in
   71.86 seconds. Production construction remains remote-only.
   `run_queryable_listening_review_progress_cycle.py` removes the remaining
   multi-command sequencing risk during week-scale review. Under one sibling
   lock, runner v1 rebuilds and independently audits any existing chain before
   append, creates only the next numbered progress report and continuity link,
   rebuilds the deterministic manifest, runs the final chain audit, verifies
   prior-history bytes, and writes `cycle_summary.json` last as the completion
   marker. Its atomically published lock owner binds the runner version,
   canonical roots, host, PID, and start time. Caught failures remove only
   cycle-owned files; output reservation is atomic, so a racing unowned
   directory is preserved. Ten focused tests and five subtests cover a real
   not-started-to-partial-to-complete three-cycle history, an unchanged
   interval, corrupted and extra prior history, continuity and final-chain
   failures after append starts, rollback, lock metadata, stale pins, unsafe
   output, exact output coverage, and the ownership race. Cycle evidence
   remains zero-hour and production runs remain remote-only.
   `audit_queryable_listening_review_progress_cycle_recovery.py` provides the
   read-only incident boundary for an abandoned lock, incomplete output, or
   partial history tail. It recursively inventories and rehashes the history,
   lock, and cycle-output trees; validates complete marker and chain identity;
   distinguishes same-host live and dead PIDs, cross-host uncertainty, legacy
   locks, orphan output, terminal progress without continuity, and invalid
   completion evidence; and repeats shape and hash checks before atomic report
   publication. Nine focused tests and 12 subtests cover those states,
   concurrent mutation, stale pins, unsafe output, locks, and interrupted
   publication. The full repository suite passes 950 tests and 392 subtests in
   75.15 seconds. Every classification disables automatic recovery and
   deletion, mutates no assessed root, counts zero hours, and remains
   remote-only in production.
   `audit_queryable_listening_review_progress_cycle_recovery_decision.py`
   binds operator triage to that recovery evidence without creating a cleanup
   path. Decision auditor v1 accepts only an exact state-to-class mapping,
   exact scope and preconditions, and either a draft or reviewed-no-mutation
   status. It verifies the complete source-pin chain, independently reopens the
   history, lock, and cycle output, recomputes the recovery classification, and
   rejects re-signed classification overrides or any assessed-state change.
   Ten focused tests and 31 subtests cover all 12 recovery states, exact
   review and policy fields, source and scope tampering, post-audit mutation,
   a state change during publication, stale pins, unsafe output, locks, and
   interrupted publication. The full repository suite passes 960 tests and
   423 subtests in 77.12 seconds. Draft and reviewed decisions both authorize
   no mutation, recovery, or deletion;
   manual-recovery-plan states require a separate execution authorization and
   a fresh recovery audit. The repository provides no cleanup executor, every
   result counts zero hours, and production auditing remains remote-only.
   `build_queryable_listening_review_progress_cycle_recovery_decision.py`
   removes the hand-authored draft step while keeping that auditor independent.
   Builder v1 accepts only a valid decision ID, hash-pinned recovery report,
   and exact 13-source registry. It revalidates the complete recovery source
   chain and current assessed state, derives the exact state, class, scope,
   preconditions, and prohibitions, and can emit only `draft_not_approved` with
   every mutation, recovery, and deletion authorization false. It repeats all
   closing hashes and state inspection after staging and immediately before
   atomic publication. Seven focused tests and 21 subtests cover all 12 states,
   independent auditor acceptance, forged classification, unsafe recovery
   flags, future time, post-audit and publication-time mutation, stale pins,
   unsafe output, locks, and interruption. The full repository suite passes
   967 tests and 444 subtests in 72.47 seconds. Every built draft counts zero
   hours, the repository still provides no cleanup executor, and production
   construction remains remote-only.
   `build_queryable_listening_review_export_registry.py` removes the remaining
   hand-authored registry step. Builder v3 derives the nonempty reviewer set
   from the fully rehashed assignment summary, requires the exact passing
   handoff-audit hash, reopens its UI registry v2, and accepts only the registered
   part filenames, ranges, and per-part row counts with no extras or shard
   recombination. It streams each sheet and ordered part sequence in lockstep and verifies
   row order, assignment and reviewer identity, timezone-aware decision time,
   playback confirmation, decisive labels, and optional-note type. It writes a
   deterministic canonical merged export per reviewer, rehashes every source
   part and handoff artifact at close, and publishes assembler-compatible
   registry v2 plus a source-bound zero-hour summary transactionally. Eight
   focused tests and 18 subtests include a real registry-v2-to-assembler-v3
   chain, deterministic merged output, empty reviewer sheets, exact registered
   part coverage, rejected shard recombination, malformed exports, stale or
   changed handoff evidence, source substitution, collisions, and interruption cleanup.
   Production registry construction is remote-only.
   `assemble_queryable_listening_reviews.py` closes the canonical merge
   boundary. It consumes that assignment summary, a hash-pinned registry of
   completed per-reviewer JSONL exports, and an exact two-source executable
   registry; rehashes the assignment ledger, every reviewer sheet, all nested
   builder inputs and sources, and every export; and streams each source sheet
   and export in lockstep against a disk-backed assignment index. Exact pass
   and protocol coverage plus each sheet's audio path, transcript, duration,
   speaker, and source must match the assignment ledger. Missing, extra,
   duplicate, reordered, reassigned, or substituted decisions fail closed. The
   assembler also requires exact JSON boolean full-playback confirmation,
   assigned reviewer identity, and a timezone-aware timestamp in every row. The
   transactional output is one deterministic provenance-bearing listening
   ledger that preserves both passes and rejects and still counts zero hours.
   Eight focused tests cover a real two-object/two-pass package through the
   independent listening auditor, deterministic output, reject preservation,
   missing and reordered rows, duplicate and unknown reviewers, changed inputs
   and sources, early host rejection, output and lock collisions, and
   interrupted-output cleanup. Production-scale assembly is remote-only.
   Finally,
   `audit_queryable_listening_reviews.py` must reconcile each final row to the
   configured minimum number of independent, provenance-bearing human passes
   with explicit full normal-speed playback confirmed for every review, all
   required and collected optional labels true, zero rejects, and a protocol
   SHA-256 that resolves to an explicitly supplied protocol artifact. Its report
   records the number of full-playback-confirmed rows for downstream binding.
   `audit_queryable_counting_receipt.py` v4 is the aggregate counting boundary.
   It hash-pins the publisher summary, contract, object, packaging-chain, and
   listening audits, both published Parquet artifacts, the underlying object
   and listening ledgers, every review protocol artifact, and the exact supplied
   publisher and auditor sources; independently rehashes all nine artifacts and
   five sources nested inside the packaging report; reconciles package,
   final-row, accepted-hour, speaker-depth, object-count, encoded-byte, full
   object-hash, and minimum-listening-pass claims; records its own source
   identity; and rehashes every input before emitting a receipt. The central
   checkpoint independently rehashes the nine fixed receipt artifacts, every
   protocol artifact, all six source files, and every nested packaging artifact
   and source, reopens all four audit reports, and rejects any nonzero
   `final_accepted_hours` without a passed receipt bound to the current publisher
   summary. Fifteen receipt tests include one real byte-sized end-to-end chain
   through source-map construction, staging, ledger construction, object audit,
   packaging audit, listening audit, receipt v4, and checkpoint validation, plus
   changed-report, artifact, source, accounting, object, packaging-chain,
   review-ledger, protocol, and incomplete-playback-confirmation failures. Seven
   receipt-specific checkpoint tests
   cover missing, matching, stale-publisher, changed-contract, changed-Parquet,
   substituted-auditor, old receipt versions, and changed nested evidence.
   `run_queryable_counting_receipt.py` now closes the production operator
   boundary after listening labels arrive. It invokes the shared 32 GiB
   heavy-worker guard before reading inputs, verifies a seven-source pin
   registry, rehashes every artifact and source named by the completed packaging
   summary, creates the listening audit, and passes only that exact evidence to
   the v4 receipt auditor. Existing outputs and locks, changed explicit inputs,
   re-signed changed package artifacts, failed listening gates, and interrupted
   receipt assembly all fail closed with partial-output cleanup. Eight focused
   tests exercise the actual byte-sized publisher-contract, packaging,
   listening, and nonzero receipt chain plus those adversarial paths. The runner
   never updates the authoritative checkpoint; independent checkpoint
   validation remains mandatory before the program total can change. The
   checkpoint CLI and refresh script now expose that promotion as an explicit
   fail-closed contract: a receipt path requires its expected SHA-256 and the
   exact publisher-summary SHA-256, while the publisher path is selectable for
   the new production package. Both files are rehashed before full validation
   and again before output. Incomplete pairs, malformed or changed hashes, and
   symlink outputs are rejected. Checkpoint JSON is fsynced to a sibling
   temporary file and atomically replaced only after every validation passes.
   The documented workflow first targets a separate candidate checkpoint and
   requires another explicitly authorized invocation for authoritative
   replacement. Eighty-eight focused checkpoint tests include path/hash-pair,
   publisher-binding, atomic-replacement, and refresh-environment coverage.
   Repository readiness does not count the synthetic row or authorize a
   production promotion. The active program remains at zero final-accepted hours
   until a real package passes all existing gates and the packaging-chain audit
   is bound into the upgraded aggregate receipt.
7. Run one fixed benchmark recipe at 1,500, 3,000, 5,000, 7,500, and 10,000
   final-accepted hours.

## Host safety closure

The repository-level host contract now fail-closes the kernel-panic failure
mode. The 18 GiB orchestration Mac is prohibited from model training, bulk
inference/alignment, bulk audio decode or transformation, diarization,
large-scale embedding/clustering, MPS workloads, and large Parquet rewrites.
Five Python heavy-compute entry points require explicit device selection and
call the shared 32 GiB memory guard before model work. The direct MPS emotion
runner independently checks the same floor. OMAC's existing transfer,
post-transfer, queryable-reproduction, AST-pilot, and fingerprint jobs remain
serialized; the future full-AST runner was tested with fakes but not deployed
or launched. This safety evidence counts zero
candidate, counted, and final-accepted hours.

## Current blockers

- The authoritative Hugging Face audit registry binds 64 reviewed repositories
  to exact discovery revisions, repository byte and file counts, and hashed
  decision artifacts. Those repositories account for 297,684,830,518 cataloged
  bytes. This is audit coverage only: mirrors and derivatives can be counted
  more than once, no payload uniqueness is inferred, and every registry source
  remains at zero candidate, counted, and final-accepted hours.
- The revision-checked coverage report reconciles 67 discovered repositories:
  64 are in the authoritative registry, three are governed by source policy,
  and none remains triage-only or unclassified.
  The unclassified queue is empty and accounts for zero cataloged repository
  bytes. This classification completeness does not imply source eligibility;
  all discovery-only accounting remains zero-hour.
- The 190.11765-hour YouTube silver pool has 640 blank listening labels and is
  permission-required.
- The IndicVoices train bridge still needs 320 pilot listening labels followed
  by per-row review passes for any proposed final subset, a complete row-level
  basic quality ledger, real music/noise scores, and the owner rights decision.
  Strict accepted hours remain zero.
- Authoritative OpenSLR43 is a redistributable CC BY-SA 4.0 source with
  2.796025 candidate hours measured from 2,064 WAV headers. All 2,064
  transcripts exactly match the Pujan manifest already represented in v6, so
  it contributes zero prior-disjoint hours. The authoritative 48 kHz audio can
  replace lower-quality derivatives after quality and packaging gates, but
  neither it nor Hugging Face resamples can add hours independently.
  `Firoj112/highquality_nepali_female_asr` at revision
  `13257de37b119a40d61d0b0ac6435a1f4b9f422f` declares the same 2,064-row
  female subset resampled to 16 kHz. Its pinned card chain is verified, but its
  935,922,786-byte payload was deliberately not retrieved because canonical
  overlap already proves zero additive hours; derivative payload-byte identity
  remains untested and is not claimed.
  `Firoj112/nepali_openslr43_tts_22050` at revision
  `87e6e6386835e7ef8af67f5e1fed5122dca9a78e` declares the same canonical
  source resampled from 48 kHz to 22.05 kHz. Its 10-file / 436,301,755-byte
  exact inventory contains eight LFS-pinned Parquet shards totaling
  436,296,826 bytes. The card, canonical measurements, source policy, and full
  transcript overlap chain are verified, so it contributes zero additive
  hours. No Parquet was retrieved; derivative row count, PCM identity,
  resampling correctness, quality, and speaker mapping remain unverified.
- `Firoj112/nepali-asr-whisper` at revision
  `d0402e62952117b9544379f760a12b798d1ce79f` declares OpenSLR54 as its sole
  source and 2,526,480 total rows. That is exactly 16 times the 157,905-row
  canonical OpenSLR54 corpus already represented in frozen v6. The pinned card
  and 294-file inventory are verified, but the 128,500,882,076-byte Parquet
  payload was not retrieved. It contributes zero additive hours. The 16x
  arithmetic is recorded as declared source expansion; payload-level duplicate
  structure and byte identity are not claimed.
- `spktsagar/openslr-nepali-asr-cleaned` at revision
  `16bedcf0406fbe05d3948dd4519afc0644960ab1` declares OpenSLR54 as the
  source, 157,905 rows, 16 kHz audio, and VAD processing of the original
  utterances. Canonical OpenSLR54 contributes 154.637111 proxy hours and is
  already represented in frozen v6. The pinned 21-file inventory and card are
  verified, but the 5,990,518,652-byte archive package was not retrieved. It
  contributes zero additive hours. Payload byte identity and quality changes
  from VAD cleaning remain untested and are not claimed.
- `lilgoose777/nepali-tts-slr54-part-{0..4}` are pinned at revisions
  `979a4504dbb22ace2cc8720099bd450cc64e0382`,
  `c21ba981a6ca94bd2cbf70732a2102d3ea802707`,
  `16213711f49d492d727b6f58e5b2a60076739b1a`,
  `e361b76ed109d6cfb379ddf17e559ea095784abd`, and
  `c5a95fc66704708ef016e1eb46814f431111b60f`. Their five schema-only
  cards collectively declare 49,381 rows across 25 repository files and
  5,111,016,374 bytes, but none contains a prose body, source declaration,
  license, recording-rights evidence, or speaker provenance. The names are not
  treated as proof of OpenSLR54 lineage. No Parquet payload was requested;
  upstream overlap remains unknown and all candidate and accepted hours remain
  zero.
- An uncapped exact-family discovery found eight additional repositories,
  `lilgoose777/nepali-tts-slr54-part-{5..9,a,b,c}`. Their pinned revisions are
  recorded in the family audit; the manually gated part `b` exposed only its
  public README, and no token or payload was used. These eight schema-only
  cards declare 118,764 rows across 49 files and 12,271,520,731 bytes, but have
  the same missing source, license, recording-rights, and speaker-provenance
  evidence as parts 0-4. Across all 13 parts the cards declare 168,145 rows and
  17,382,537,105 repository bytes. The aggregate row count is not treated as an
  overlap or lineage proof. All 13 remain at zero candidate and accepted hours.
- `SonishMaharjan/asr_nepali_0` at revision
  `92c8a840a96b9ea45cb745d4204e636e716f0682` has a verified 10-file,
  1,347,624,296-byte inventory including two tar archives. Its 25-byte card
  contains only `license: unknown`; it supplies no original source, recording
  rights, duration, language, speaker, or overlap evidence. The archives were
  not requested, and all candidate and accepted hours remain zero.
- `biplov-thapa/nepali-tts` at revision
  `6b396397d706a13d318a4ab4f8dd831e77121510` has 10,001 repository files:
  9,998 WAVs totaling 2,667,032,906 bytes, two CSV manifests, and
  `.gitattributes`. There is no README or license. The two revision-pinned CSVs
  were the only retrieved files and align exactly for 19,290 unique rows, but
  9,292 `final` rows reference WAVs absent from the repository. The 9,998
  present rows comprise 1,132 labeled `common_voice` and 8,866 labeled only
  `final`; neither label supplies complete upstream provenance, original
  recording rights, speaker identity, or verified duration. No WAV was
  requested. The repository remains zero-hour and is blocked as incomplete.
- `lilgoose777/nepali-podcast-code-switch-asr-dataset` at revision
  `f54a9338bfb47679380d8d901332d00f993eac96` has a verified eight-file,
  1,762,963,236-byte inventory. Its YAML-only card declares 7,624 rows split as
  6,099 train, 762 validation, and 763 test, but provides no license, prose,
  original source, recording rights, or speaker provenance. Those split counts
  and the audio/text schema match the already materialized 34.552001-hour
  `Bijay13/nepali-podcast-code-switch-asr-dataset`, but all six Parquet LFS
  hashes and sizes differ. Schema-level similarity is therefore not claimed as
  payload or audio identity. Only both 637/659-byte cards were retrieved; no
  Parquet was requested. The Lilgoose repository remains zero-hour pending
  provenance, rights, overlap, quality, speaker, and listening gates.
- `bibekshrestha2070/nepali-audio-deepfake-dataset` at revision
  `bd1b0905052fe5e3864e54bbd8896e1ea1d2e5e3` has no README or license. Its
  pinned inventory contains 2,064 `real/` WAVs and 2,064 `fake/` WAVs totaling
  660,661,632 bytes. The only retrieved payload was its 309,615-byte CSV, which
  pairs every real basename one-to-one with a label-1 fake basename. All 2,064
  real filename stems exactly match the canonical OpenSLR43 key index already
  represented in v6. This is filename identity only; audio bytes were not
  compared or downloaded. The real lane is non-additive, and the manifest's
  fake lane is synthetic/manipulated rather than clean human TTS. Both remain
  zero-hour.
- `RikeshSilwal/speecht5_tts_nepali_slr43_slr143_slr54_filtered_CLEANED_slr43`
  is pinned at revision `ac0e30c622d4b1c9f46800fe2afd759d7a234a9d` with
  four repository files / 511,012,079 bytes in discovery metadata. The full
  file-metadata endpoint remained stuck for 20 minutes and its isolated OMAC
  process was terminated and recorded; it requested and retrieved no payload.
  A separate 100 KB-capped direct request retrieved only the 586-byte README,
  whose response header confirms the exact commit. The YAML-only card declares
  1,959 16 kHz rows but has no license, prose, original source, recording
  rights, or speaker provenance. The repository name and reduced row count are
  not treated as proof of OpenSLR43 lineage. Candidate and accepted hours remain
  zero.
- `lilgoose777/nepali-tts-slr43-female` is pinned at revision
  `e8f6ee9f2661af0051422d2bce2c4d8ce36d0955` with three repository files /
  317,347,915 bytes in discovery metadata. A 100 KB-capped direct request
  retrieved only the 402-byte README, whose response header confirms the exact
  commit. The YAML-only card declares 2,064 rows at 16 kHz but contains no
  license, prose, original source, recording-rights evidence, or speaker
  provenance. Its name and row count are not proof of OpenSLR43 lineage; no
  Parquet payload was requested. Candidate and accepted hours remain zero.
- `Dristi-wiseyak/parler_tts_nepali` is pinned at revision
  `1a36a389917873f1cfc1b504913950e2f277e4a1` with 339 repository files /
  172,752,801 bytes. Its bounded repository metadata has no README or license
  tag. The exact-revision 75,986-byte `tts.jsonl` contains 335 unique rows that
  map one-to-one onto all 335 WAV metadata entries; every row explicitly points
  under `generated_audio/`. The generated lane is excluded from the clean
  human-recording corpus, and the repository provides no original source,
  recording-rights, or speaker provenance. No audio payload was requested;
  candidate and accepted hours remain zero.
- `maharjanabeeral/nepali-asr-dataset` is pinned at revision
  `9b82489ef63cda7eacd578066d53c4fb2ab2ee26` with five repository files /
  61,585,510 bytes. Its exact-revision 567-byte YAML-only card declares three
  16 kHz splits totaling 2,552 rows but contains no prose, license, original
  source, recording-rights evidence, or speaker provenance. The repository
  name and split counts do not establish lineage or overlap. No Parquet payload
  was requested; candidate and accepted hours remain zero.
- `maharjanabeeral/new-nepali-asr-dataset` is pinned at revision
  `c60a0b3d662de0ba6c1b7c1cdeac6e3bb5240e11` with three repository files /
  61,527,218 bytes. Its exact-revision 346-byte YAML-only card declares one
  16 kHz split with 2,552 rows but contains no prose, license, original source,
  recording-rights evidence, or speaker provenance. Sharing an author and row
  count with another repository does not prove payload identity or lineage. No
  Parquet payload was requested; candidate and accepted hours remain zero.
- `maharjanabeeral/nepali-asr` is pinned at revision
  `855c0cfd9d39cb2c30aaa9cf3bdbdf1e341dbfef` with three repository files /
  7,825,333 bytes. Its exact-revision 346-byte YAML-only card declares one
  16 kHz split with 353 rows but contains no prose, license, original source,
  recording-rights evidence, or speaker provenance. The repository name,
  schema, and row count do not establish lineage, duration, overlap, quality,
  or acceptance. No Parquet payload was requested; candidate and accepted
  hours remain zero.
- `milanakdj/nepali_speech_english_translation_dataset` is pinned at revision
  `e069b00b1a8ba59f3988bf7916eea8d7aa40ca2f` with three repository files /
  42,867,515 bytes. Its 2,466-byte prose card claims 93 native-speaker 16 kHz
  WAV recordings, manual quality verification, AI-assisted description text,
  and `CC-BY-4.0`. The Hub metadata has no license tag, and the card provides no
  contributor consent or releases, recording ownership or relicensing chain,
  stable speaker identities, duration, overlap, or listening evidence. No
  Parquet payload was requested; candidate and accepted hours remain zero.
- `AshutoshGajraj/NepaliTTS` is pinned at revision
  `d979a54b71efbc4b6d9c814784a0fc11dcf329e0` with 111 repository files /
  37,076,328 bytes. The pinned inventory and exact-revision 404 response verify
  that it has no README or license. Its 15,955-byte Parquet manifest contains
  109 unique Devanagari sentences whose `audio_path` values map exactly
  one-to-one onto all 109 WAV inventory entries; the manifest exposes only
  `audio_id`, `sentence`, and `audio_path`. It provides no source, recording
  rights, speaker provenance, duration, overlap, or listening evidence. No
  audio payload was requested; candidate and accepted hours remain zero.
- `lilgoose777/nepali-tts-massive-combined` is pinned at revision
  `607ae1ac4d0822381323abfd2c770fb50e9bf767` with four repository files /
  32,954,414 bytes. Its exact-revision 494-byte YAML-only card declares 99
  train and 132 test rows with 16 kHz audio, text, and text-description fields,
  but has no prose body, license, original source, recording-rights evidence,
  or speaker provenance. The repository name and schema do not establish
  lineage, overlap, duration, or acceptance. No Parquet payload was requested;
  candidate and accepted hours remain zero.
- `lilgoose777/nepali-tts-amitpant7-parler` is pinned at revision
  `1f7fe139507a199352816194e54ee267bb14ec98` with three repository files /
  7,257,367 bytes. Its exact-revision 390-byte YAML-only card declares 67 rows
  with 16 kHz audio, text, and text-description fields but contains no prose,
  license, original source, recording-rights evidence, or speaker provenance.
  The repository name is not treated as proof that its payload is generated or
  as proof of upstream identity. No Parquet payload was requested; candidate
  and accepted hours remain zero.
- `lilgoose777/nepali-tts-openslr43` is pinned at revision
  `392499507cbfc833b53ddb0298270d52d61761c1` with three repository files /
  7,066,687 bytes. Its exact-revision 390-byte YAML-only card declares 64 rows
  with 16 kHz audio, text, and text-description fields but contains no prose,
  license, original source, recording-rights evidence, or speaker provenance.
  The card does not mention OpenSLR43, and the repository name is not treated as
  proof of canonical lineage or overlap. No Parquet payload was requested;
  candidate and accepted hours remain zero.
- `lilgoose777/nepali-tts-openslr43final` is pinned at revision
  `501f472feb5f63f3d9eb8cd76fe63425a6913e14` with six repository files /
  214,563 bytes. It has no README or license tag; its five tiny Parquet shards
  contain 2,064 rows whose normalized text sequence exactly matches the
  authoritative OpenSLR43 line index. All 2,064 embedded audio byte fields are
  null, and every audio path is a transient `/content/tmp...` build path absent
  from the repository. The ten text-description values add no audio object,
  speaker provenance, or independent rights evidence. The repository is an
  exact-text, no-audio, nonadditive metadata mirror and remains at zero
  candidate and accepted hours.
- `DataoceanAI/India_Nepali_Speech_Recognition_Corpus` is pinned at revision
  `0ce7badf2a949c32fe2c2ca963347f7ba0df00bc` with two repository files /
  2,659 bytes. Its exact 240-byte card identifies vendor product `King-ASR-665`
  and claims 200 hours, 400 people, India Nepali, 16 kHz/16-bit mobile
  recordings, with an external Dataocean URL. The repository contains no audio
  or transcript manifest and provides no license, consent, recording-rights
  chain, row-level speaker map, decoded duration, overlap, quality, or listening
  evidence. The 200 hours remain an unverified vendor claim, not candidate or
  accepted corpus duration; all accounting fields remain zero.
- `Arun-Shrestha/Nepali-Parallel-Speech-Text` is pinned at revision
  `dd0e927b95f31f7d767dd2248d14c4930dfd523d` with one 2,504-byte repository
  file. Exact inventory and a revision-bound README 404 prove that the only
  object is `.gitattributes`; there is no card, manifest, audio, license,
  recording provenance, speaker metadata, duration, overlap, quality, or
  listening evidence. The repository name is not corpus evidence, so candidate
  and accepted hours remain zero.
- Six additional public repositories were independently verified as empty at
  their pinned revisions: `lilgoose777/nepali-tts-emotion-parler`,
  `lilgoose777/nepali-tts-fleurs-parler`,
  `lilgoose777/nepali-tts-slr43-parlerfinal`,
  `DipeshKarki101/nepali-asr-processed`,
  `wandererupak/improved-nepali-asr`, and
  `yushan-wiseyak/Text-to-Speech-Nepali-dataset`. Each contains only one
  `.gitattributes` object, has no license tag, and returns a revision-bound 404
  for README.md. None has a card, manifest, audio, recording provenance, or
  speaker metadata. Each remains at zero candidate and accepted hours.
- `Susan774/clean_male_nepali_voice` is pinned at revision
  `6808f5bbe8fff1da0d98790d50a56969ddb1f021` with three repository files /
  19,999,844 bytes. Its exact 522-byte YAML-only card declares 857 rows, 48 kHz
  audio, `speaker_id`, text, and age, gender, and accent fields, but contains no
  prose provenance or license. The repository requires manual access; a bounded
  unauthenticated 1,024-byte probe returned HTTP 401 and wrote no Parquet
  payload. Recording source, contributor rights, consent, speaker identity,
  duration, overlap, quality, and listening evidence remain absent, and the
  declared demographic fields require privacy review. Candidate and accepted
  hours remain zero.
- `Bibek1129/nepali-number-speech-to-text` is pinned at revision
  `c4f54caecc3fc1e43d91fed7bb377b91de7c5e4f` with three repository files /
  771,771,894 bytes. Its exact 404-byte YAML-only card declares Apache-2.0,
  21,274 rows, and one 771,769,183-byte Parquet object, but names no upstream
  recording source, contributor-rights chain, consent terms, or speakers. A
  historical deterministic 1,200-row sample contains 1,200 unique audio hashes
  and 0.807152 decoded hours; its 14.309452-hour full-corpus figure is a sample
  projection, not measured duration. All 21,274 transcripts are numeric strings,
  making this a narrow-domain source rather than a general TTS base. Full PCM
  deduplication, listening review, and packaging are absent, so candidate and
  accepted hours remain zero.
- `biplov-thapa/nepali-tts-streamable` is pinned at revision
  `adf78318bb6287e802950dd3c1840f9c7dc589c5` with nine repository files /
  4,940,578,171 bytes. Its exact 401-byte YAML-only card declares Apache-2.0,
  19,290 rows, 24 kHz audio, text, and seven Parquet shards, but contains no
  prose recording source, contributor-rights chain, consent terms, or speaker
  provenance. Historical full materialization measured 19,290 rows and
  30.452238 gross hours, while exact audio deduplication found only 3,230 unique
  rows / 6.292685 hours and 16,060 duplicate-surplus rows. The exact-revision
  source URL and aggregate match the 19,290-row / 30.452238-hour `biplov_tts`
  slice already present in the frozen publisher package, so this mirror is
  nonadditive; that binding does not claim row-by-row identity. A 160-row
  listening pack remains entirely unlabeled. Candidate, counted, and accepted
  hours therefore remain zero.
- `rakshya34/common_voice_nepali_17` is pinned at revision
  `e44fa5d70c3fd6e40815b38f999d03ba665ec028` with three repository files /
  5,894,927 bytes. Its exact-revision 458-byte YAML-only card declares 283 rows
  with 48 kHz audio and Common Voice-like path, accent, locale, and transcript
  fields, but contains no prose, source URL, release identifier, or license.
  The repository name and schema are not treated as proof of Mozilla Common
  Voice lineage or licensing. No Parquet payload was requested; candidate and
  accepted hours remain zero.
- `rakshya34/common_voice_nepali_13` is pinned at revision
  `d0d8874f232267d8b461aeed5045070d00d241da` with three repository files /
  3,953,263 bytes. Its exact-revision 458-byte YAML-only card declares 173 rows
  with 48 kHz audio and Common Voice-like path, accent, locale, and transcript
  fields, but contains no prose, source URL, release identifier, or license.
  It is independently blocked rather than inheriting lineage or rights from
  another similarly named repository. No Parquet payload was requested;
  candidate and accepted hours remain zero.
- `Subu19/Nepali_ASR` is pinned at revision
  `e6a7778e1aea451f69fc2e838cf5514c22f387d9` with 52 repository files /
  22,573,651 bytes, including 47 WAVs. Its exact-revision 78-byte card contains
  only language, task, and Roman-transcription tags, with no license or prose
  provenance. Three tiny manifests agree exactly on 40 unique Romanized
  transcript-to-WAV mappings, but seven inventory WAVs are unreferenced. This
  establishes partial query metadata, not recording source or rights, speaker
  identity, duration, overlap, quality, or acceptance. No audio payload was
  requested; candidate and accepted hours remain zero.
- `darvilab/nepali-asr-community-data` is pinned at revision
  `da47a9b904762d98c0d95da234f5b222924780ca` with 20 repository files /
  3,600,722 bytes, including nine WAVs and nine per-recording JSON files. The
  exact-revision card says recordings were contributed through a public Gradio
  app and labels the dataset only as `Apache`, without a Hub license tag or an
  exact license version. It supplies no contributor terms, consent or release,
  recording-ownership evidence, or relicensing chain. All nine JSON records map
  exactly one-to-one to inventory WAVs and contain prompted text, but all nine
  also carry demographic or surname fields while none carries a rights field.
  Privacy review is therefore required independently of the unresolved rights.
  No audio payload was requested; candidate and accepted hours remain zero.
- `chhatramani/Nepali_TTS_55hrs` at revision
  `8fc2b7197af391a7547ac0568a0573e3ccb11e49` is an empty public repository:
  its only 2,461-byte file is `.gitattributes`, with no README, audio, metadata,
  or license. The repository name is not corpus evidence and counts zero hours.
- `itsbib/nepali-asr-processed` at revision
  `a725086a491c658460de3c722d30cabece9ecb1a` has 143 Parquet shards totaling
  16,293,641,737 repository bytes. Its pinned 538-byte card declares 157,905
  rows but has no prose body, source, license, recording-rights evidence, or
  speaker provenance. That row count is not treated as proof of OpenSLR54
  identity. The payload remains unrequested, upstream overlap remains unknown,
  and all candidate and accepted hours remain zero.
- `iamTangsang/OpenSLR54-Nepali-ASR` at revision
  `2382bbae14eb4d04527efd09d1cdd87290337e3d` has 16 Parquet shards totaling
  6,402,734,253 repository bytes. Its pinned 723-byte card declares 136,083
  rows but has no prose body, source declaration, license, recording-rights
  evidence, or speaker provenance. The repository name is not treated as proof
  that the payload derives from OpenSLR54. The payload remains unrequested,
  upstream overlap remains unknown, and all candidate and accepted hours remain
  zero.
- `rishi70612/cleaned-nepali-asr-dataset` at revision
  `f6644954becd86040599c8cf349aaa47aadd8ecc` has 12 Parquet shards totaling
  5,950,506,036 repository bytes. Its pinned 482-byte card declares 157,905
  rows but has no prose body, source declaration, license, recording-rights
  evidence, or speaker provenance. Prior sampling found exact-text overlap, but
  that sample is not treated as proof of full payload identity. The payload
  remains unrequested, upstream overlap remains unknown, and all candidate and
  accepted hours remain zero.
- `rishi70612/nepali_asr` at revision
  `5ad0b6ffaf45d4b4456b7f4e4f0938788603ee84` and
  `rishi70612/validation_nepali_asr` at revision
  `63fd76bd88bbd706ff8af826b0c5812435c0f51c` each contain 615 WAV objects.
  Their complete pinned audio path, LFS SHA-256, and size maps are identical:
  615 matches covering 3,136,729,984 bytes, with 615 unique hashes. Therefore
  the validation repository contributes zero audio objects relative to the
  first and neither 3.14 GB payload was downloaded. The first card describes
  over five hours of English speech collected from YouTube but supplies no
  source URLs, license, or original-recording rights evidence. The second card
  is an unfilled template with its source and license marked as needing more
  information. Repository names are not proof of Nepali language. Both remain
  blocked from candidate and accepted hours by language, provenance, rights,
  quality, and listening gates.
- `34data/v13-nepali-speech-to-text-dataset` at revision
  `82bac20301b022153f6bea2be7c03f89c1df61b6` contains only `.gitattributes`
  and a 1,114,784,952-byte `data_001.zip` object. It has no README or license
  tag. `SumitMdhr/NEPALI-ASR` at revision
  `c1a946ef609a9a7816e9ef85c7192ec1724a3064` contains a
  1,108,399,034-byte `audio.tar.gz`, a CSV, a loader script, and
  `.gitattributes`, also with no README or license tag. The bounded retriever
  refused the latter inventory before any file retrieval because its source
  card contract was already blocked. Neither archive was requested, and both
  repositories remain at zero candidate and accepted hours.
- `pujanpaudel/nepali_speech_to_text` is pinned at revision
  `1bb301b5b39f7a36c1a4b8985ca5f491037a1df4` with 16 repository files /
  5,452,414,679 bytes. Its exact 3,828-byte card declares MIT, 8,207 rows,
  14 Parquet shards, and a 22.87-hour mixture of Common Voice 20, FLEURS,
  OpenSLR143, OpenSLR43, and Nepali Parliament audio. All 14 LFS SHA-256 values,
  filenames, and sizes bind to the historical full materialization at 8,207
  unique-audio rows / 22.064526 measured hours; that same source URL and
  aggregate are already present in the frozen publisher package. The repository
  MIT tag is not treated as relicensing the upstream recordings. Canonical
  evidence source-key maps all 4,363 FLEURS rows / 14.509983 hours, and the same
  count and duration have exact-audio overlap with Shunyalabs. OpenSLR43's 2,064
  and OpenSLR143's 675 rows are exact-text mappings only, while 772
  Common Voice-shaped rows / 0.815100 hours do not prove release identity. The
  remaining 333-row 44.1 kHz Parliament-shaped lane has no item-level recording
  URLs or rights chain. Historical comparison leaves 3,844 rows / 7.554543
  hours fresh to Shunyalabs, but this is context rather than additive program
  accounting because the full aggregate is already frozen and rights remain
  `unknown_do_not_train`. Machine QC flags 5,526 rows / 13.686760 hours;
  speaker provenance and listening review are absent. Candidate, counted, and
  accepted hours remain zero.
- `kshitizzzzzzz/Nepali_ASR_Data` is pinned at revision
  `6ab2b52eb9c37f4668b2681072e92c51dfa3960d` with five repository files /
  948,810,922 bytes. Its exact 598-byte YAML-only card declares MIT and 2,650
  rows across three Parquet shards. All three filenames, sizes, and LFS SHA-256
  values bind to the historical full materialization at 2,650 unique-audio rows
  / 3.404901 measured hours; the same source URL and aggregate are already
  present in the frozen publisher package. Every normalized transcript also
  exactly overlaps the prior local text catalog, leaving zero locally fresh
  rows or hours. The MIT tag does not prove original recording rights, all rows
  trigger the current sample-rate quality rule with additional risks present,
  both 160-row listening packs remain entirely unlabeled, and speaker
  provenance and final packaging are absent. Candidate, counted, and accepted
  hours remain zero.
- `lilgoose777/nepali_speech_english_translation_shuffle_dataset` is pinned at
  revision `11854856d16300bd6aee28bc929e270dabb09d27` with five repository
  files / 827,340,760 bytes. Its three exact LFS-pinned Parquet shards bind by
  filename and size to the historical full row ledgers: 1,062 internally unique
  encoded and PCM audio objects / 2.354778 measured hours. No exact PCM overlap
  was found in the preserved 272,400-row historical reference scope, but that
  limited comparison is not a current prior-disjoint guarantee. The card
  describes `sentence` as an English translation, not a Nepali verbatim TTS
  transcript, and names no original recording source, speakers, collection
  process, attribution chain, consent, or recording-rights evidence. Its blanket
  16 kHz claim is contradicted by the full ledger: 959 rows are 44.1 or 48 kHz
  and 672 rows are stereo. Machine QC flags 51 rows / 0.158467 hours as very
  quiet, and all 160 listening rows / 0.394670 hours remain unlabeled. The CC BY
  4.0 repository tag does not close the original-recording rights chain.
  Candidate, counted, and accepted hours remain zero.
- `lilgoose777/nepali-english-speech-data` is pinned at revision
  `6bdb929e27d8e2a34d208e66ddb4901862a92eb8` with three repository files /
  42,866,003 bytes. Its exact 954-byte card and 42,862,588-byte LFS-pinned
  Parquet identity bind to historical full-row ledgers containing 93 unique
  encoded and PCM audio objects / 0.267604 measured hours, all 16 kHz stereo.
  Thirty-one English translation strings overlap the local text catalog; the
  historical no-overlap estimate of 0.178403 hours is context only, not an
  additive TTS candidate. No exact PCM overlap was found in the preserved
  272,400-row historical reference scope, but that is not a current disjointness
  guarantee. The card identifies `sentence` as an English translation rather
  than a Nepali verbatim transcript and provides no original recording source,
  speaker provenance, collection/consent evidence, or recording-rights chain.
  Machine QC flags 25 rows / 0.082147 hours as very quiet, and all 93 listening
  rows remain unlabeled. Candidate, counted, and accepted hours remain zero.
- Authoritative OpenSLR143 has been retrieved and measured on omac at 675 rows
  / 1.241604 hours: 1.008236 female-lane hours and 0.233367 male-lane hours.
  All 675 WAVs decode at 22.05 kHz mono with unique PCM hashes; 85 rows carry
  clipping-risk flags. All 675 rows exactly match normalized text in the
  8,207-row Pujan manifest already represented in v6, so OpenSLR143 contributes
  zero prior-disjoint hours. Exact audio identity remains unresolved because the
  Pujan copy was resampled. Accepted hours remain zero pending music/noise
  scoring, individual speaker verification, listening review, and research-only
  policy application.
- Google FLEURS `ne_np` is pinned to Hugging Face revision
  `10b20dadef85684efea8561331323382da703432`. Its three verified TSV blobs contain
  4,363 rows / 14.509983 metadata hours, including 1,914 upstream female-labeled
  utterances / 6.614333 hours. The pinned loader proves 16 kHz. Every filename
  maps uniquely to one Pujan reference row, and all 4,363 matches have identical
  frame counts and sample rates. This closes additive opportunity at zero while
  leaving PCM identity unresolved because the 2.64 GB canonical audio archives
  have not been retrieved. All rows remain audio-unresolved, speaker-unresolved,
  quality-unreviewed, and final-unaccepted.
- Common Voice Scripted Speech 26.0 Nepali is pinned to MDC dataset
  `cmqi732rk00himf07x3hy8twt` and release `cv-corpus-26.0-2026-06-12`. The official
  page reports a 42,381,680-byte archive, 1,739 clips / 2.00 recorded hours,
  1,204 validated clips / 1.38 validated hours, and 63 hashed source speakers.
  It also forbids speaker re-identification and re-hosting or re-sharing the
  dataset. Source policy v7 therefore classifies it as `research_only` and
  non-redistributable despite the CC0 license label. The unauthenticated API
  returns 401, no `MDC_API_KEY` is available to omac, and terms acceptance is
  unverified. The frozen Pujan manifest contains 772 unique Common Voice-shaped
  paths totaling 0.815100 materialized hours; this is the exact future overlap
  target but does not reconcile the source card's 1.71-hour Common Voice 20
  claim or prove release-to-release identity. No archive was retrieved and no
  hours count.
- AI4Bharat Rasa Nepali is pinned to Hugging Face revision
  `632f55c7ac590219d41cd7adffce5b440e4604f5`. Its authenticated metadata
  inventory contains 64 LFS-pinned Parquet shards totaling 17,869,932,951
  bytes. The verified CC BY 4.0 source card reports 31,255 utterances / 55.10
  hours at 48 kHz mono: one female source speaker lane at 28.74 hours and one
  male lane at 26.36 hours. Source policy v7 marks the data redistributable with
  attribution, while preserving the separate gate requirement. Only the local
  orchestration host is currently authorized; no token was recorded or copied,
  and omac has not retrieved any Parquet. Duration, row-level speaker mapping,
  audio fingerprints, prior-corpus overlap, quality, listening, and acceptance
  are all unresolved, so counted and final-accepted hours remain zero.
- InfoBay's single- and dual-channel Nepali call-center listings are pinned to
  revisions `db67b02aea57583e2ac65bb8ad157b82f09d123e` and
  `f2b8472e6da1dc7a2d268094fbb6a77f31ff42ab`. Each card claims 235,410
  Nepali hours at 8 kHz, but each also says the repository contains samples
  only and that the full dataset requires enterprise licensing. The exact
  inventories contain 13 files / 142,427,727 bytes: three single-channel and
  six dual-channel LFS-pinned sample WAVs totaling 142,405,182 bytes, plus the
  two cards and repository metadata. No sample audio was retrieved. The
  listings expose no complete manifest, transcript payload, speaker-depth
  distribution, or cross-listing identity proof. Their CC BY 4.0 tags apply to
  the sample cards/repositories; full-data rights remain `permission_required`.
  The two identical claims are not summed as unique hours. The
  acquisition queue requires a no-audio manifest plus license, consent, PII,
  transcript, speaker, dedupe, and bounded evaluation evidence before any bulk
  delivery. Claimed, candidate, counted, and final-accepted hours remain
  separated; strict candidate and accepted hours are zero.
- The current ten-query Hugging Face discovery found 59 metadata leads, 11
  with declared-license tags and 48 without them. The largest newly surfaced
  repository, private `voidash/nepali-speech-corpus-v4`, is not new data. At
  revision `46fa3071fc56b27b9f1f0f6a102585bb81606f42`, its 67,494,487,970-byte
  tree contains exact LFS hashes for frozen v6 segments and speakers. Its
  README is stale, labeling the package v5 and claiming 793,973 rows / 1,781
  hours, while the immutable v6 baseline is 791,762 rows / 1,773.804584 hours.
  Exact index identity takes precedence; the package contributes zero additive
  hours and its 47 audio Parquet shards were not downloaded.
- A metadata-only refresh of the same ten queries and 20-result cap completed
  without API errors at `2026-07-19T22:57:05.513622+00:00`. A hash-bound drift
  audit ties the prior 59-row discovery to the authoritative coverage report,
  where 56 rows are registry-bound and three are policy-governed. The refreshed
  repository set, exact revisions, byte and file inventories, declared rights,
  gating, and access flags are all unchanged. No payload was downloaded and no
  corpus hours were inferred. A second metadata-only refresh at
  `2026-07-19T22:58:12.668201+00:00` verified all 13 repositories in the
  supplemental SLR54 family discovery against the same authoritative coverage
  artifact. The checkpoint reconciles the two current audits
  by repository identity: 72 observations minus five overlaps equal all 67
  unique authoritative repositories. Exact revisions, byte and file
  inventories, declared rights, gating, and access flags have zero drift
  across the full union. Typed `hf_discovery_revision_freshness` reports full
  coverage. Both prior refresh audits remain historical evidence; the six new
  current discovery, summary, and audit artifacts previously brought the
  authoritative checkpoint to 759 unique paths. No payload was downloaded and
  all freshness accounting remains zero-hour.
- A wider metadata-only pass raised the same ten queries from 20 to 100 results
  per query and completed at `2026-07-20T00:14:43.678182+00:00`. It found 115
  unique exact-revision repositories with no metadata errors or retries. The
  collector now applies explicit per-repository timeouts and bounded retry
  backoff so an unresponsive Hub metadata request cannot block an overnight
  run indefinitely. The expanded coverage report reconciles every repository:
  64 are bound to the authoritative registry, three are policy-governed, and 48
  have explicit triage decisions. Repository trees total 950,372,990,346 bytes;
  zero repositories and zero bytes remain unclassified. Repository bytes are
  metadata inventory measures, not unique audio bytes or eligible hours. The
  expanded revision-bound audit queue is complete.
- `saileshbro/nepali-cs-asr` is pinned at revision
  `0d37196451d6a369c9a1901ff1a795903bc0ea27`: 387 repository files /
  36,077,267,085 bytes. Its exact inventory contains one 9,243-byte README and
  385 Parquet payload shards; no payload shard was retrieved. The card claims
  20,805 clips / 58.42 hours from 161 public YouTube videos across 20 channels,
  with per-clip video IDs and offsets. It documents an uploader assertion of
  research fair use and tells users to verify original-channel terms, but does
  not document channel-owner permission or speaker voice consent. Public
  availability and the repository's CC BY-NC 4.0 tag do not establish upstream
  recording or TTS rights. The source is held at zero candidate, counted, and
  final-accepted hours.
- `sumanpaudel1997/nepali-asr-benchmark` is pinned at revision
  `e1c97df8f28b74017c39846aa8dda3d65b4e8277`: 20 repository files /
  4,336,182 bytes. The card explicitly states that source audio is not
  redistributed. All 18 digest-bound Parquet files were retrieved within a
  5,000,000-byte ceiling after the generic retriever was corrected to verify
  each canonical LFS pointer Git blob separately from downloaded content
  SHA-256. Full schema inspection verifies 59,442 rows with only utterance ID,
  reference, hypothesis, WER, CER, model, and test-set columns. There is no
  audio column. This is an ASR prediction/error benchmark, not additive TTS
  audio, so candidate, counted, and final-accepted hours remain zero. The two
  tier-1 audits leave no tier-1 sources in the queue.
- `lilgoose7777/slr-combined-nepali-tts2` and
  `lilgoose7777/slr-combined-nepali-tts` are independently pinned at revisions
  `8105a12a193b5efe285a8f35b87674bc920be0da` and
  `a59b061af58e06c230c9dc060875dc6c8e35e146`. Their repositories contain 46
  files / 19,771,241,086 bytes and 45 files / 19,217,758,006 bytes,
  respectively. Each has a 403-byte autogenerated schema-only card with no
  license or prose body; the cards declare 177,221 and 178,697 rows with audio,
  text, and text-description fields but identify no original corpus, rights
  chain, speakers, duration, or overlap. Only the two README files were
  retrieved. The 44- and 43-shard payloads remain unrequested because the
  provenance gate is already blocked. Both sources remain zero-hour; at that
  stage they reduced the expanded unclassified queue to 41 sources and brought
  the checkpoint to 813 unique evidence paths.
- `kkarhm/nepali-english-asr` is pinned at revision
  `5a5e7b7571827736b0e49a5d3dc9b272ede5212c`: 32 repository files /
  14,343,706,983 bytes. Its 364-byte autogenerated card declares 32,299 rows
  with audio and text fields but has no prose body, license, original recording
  source, rights chain, speaker provenance, duration, or overlap evidence. Only
  the README was retrieved and verified against the pinned inventory; all 30
  Parquet shards remain unrequested because the provenance gate is already
  blocked. The source remains zero-hour; at that stage it reduced the expanded
  unclassified queue to 40 sources / 542,582,466,008 bytes and brought the
  checkpoint to 818 unique evidence paths.
- `kkarhm/nepali-english-codemixed-asr` and
  `Shyyamsh/nepali-english-codemixed-asr` are pinned at revisions
  `92139275b45d32bdd33d146dcdb6445e9fa5f89a` and
  `0780b3f91a937dad9ae6164b08259a6cbbf1e92e`. Each repository has 27 files /
  11,550,489,498 bytes and the same 363-byte schema-only card declaring 137,405
  audio/text rows. Exact inventory comparison proves that all 25 Parquet paths,
  sizes, and LFS SHA-256 digests match, representing one 11,550,486,631-byte
  payload rather than two additive corpora. Neither card provides a license,
  original recording source, rights chain, speaker provenance, duration, or
  independent overlap evidence. Only the cards were retrieved. Both sources
  remain zero-hour; at that stage they reduced the expanded unclassified queue
  to 38 sources / 519,481,487,012 bytes and brought the checkpoint to 831
  unique evidence paths.
- `tonibirat/Sagarmatha-ASR-Nepali-Diamond-V2` is pinned at revision
  `f5b4fa2bcf84b83257e6d5f6690b2469afbbfd7f`: 17 repository files /
  6,814,173,101 bytes. Its 520-byte schema-only card declares 14,604
  audio/text/duration/original-ID rows but provides no license, recording
  source, rights chain, speaker provenance, or overlap evidence. Only the card
  was retrieved; all 15 Parquet shards remain unrequested and the source stays
  at zero hours.
- `maharjanabeeral/nepali-asr-dataset-mapped` is pinned at revision
  `b65b30305c4f0b2912b7dd99a65c8643e9160b7a`: 60 repository files /
  5,200,090,425 bytes. Its exact generated card declares 29,718 rows containing
  only precomputed `input_features` arrays and token `labels`; the inventory
  contains no standalone audio files. This is a model-training representation,
  not queryable TTS audio. The 58 Parquet shards remain unrequested and the
  repository is excluded at zero hours.
- `maharjanabeeral/nepali-asr-dataset-final` is pinned at revision
  `5e0da19c9da2bf4dd133dd25bbec2ff5e03a0b93`: 10 repository files /
  3,309,192,663 bytes. Its 361-byte schema-only card declares 29,718
  audio/sentence rows but has no license, original recording source, rights
  chain, speaker provenance, duration, or overlap evidence. Only the card was
  retrieved; all eight Parquet shards remain unrequested. The source stays at
  zero hours. At that stage these three decisions reduced the expanded
  unclassified queue to 35 sources / 504,158,030,823 bytes and brought the
  checkpoint to 848 unique evidence paths.
- `Ayushma08/nepali-asr-cleaned`, `lilgoose777/nepali-tts-merged`, and
  `wandererupak/nepali_asr_evaluation_data` are independently pinned at their
  exact discovery revisions. They contain 10 files / 3,312,006,727 bytes, seven
  files / 2,284,809,729 bytes, and six files / 2,278,197,669 bytes. Their
  generated cards declare 29,718, 7,088, and 4,428 audio-bearing rows but have
  no prose body, license, original recording source, rights chain, stable
  speaker provenance, duration evidence, or overlap evidence. Only the three
  cards were retrieved; all payload shards remain unrequested and each source
  stays at zero hours.
- `gam30/Nepali-asr-train-val` is pinned at revision
  `3639cc9f9c535257f4c364ca3719b88a874837c8`: seven repository files /
  2,238,688,746 bytes. Its card claims 19,775 rows / 19.41 hours from an
  unspecified OpenSLR corpus, with 40% of rows augmented using crowd, traffic,
  construction, or wind noise. It gives no OpenSLR release ID, source URL or
  revision, upstream license, rights chain, row identity, prior-overlap basis,
  or augmentation manifest. The claimed hours are not additive evidence, and
  the five Parquet shards remain unrequested. At that stage these four
  decisions reduced the expanded unclassified queue to 31 sources /
  494,044,327,952 bytes and brought the checkpoint to 870 unique evidence
  paths.
- Six public `Bijay13` ASR variants are independently pinned at their exact
  discovery revisions. Their schema-only cards declare between 6,300 and
  11,220 audio/sentence/text rows but contain no prose body, license, original
  recording source, rights chain, speaker provenance, duration evidence, or
  overlap evidence. Exact inventory comparison proves that
  `nepali-asr-dataset-2-cleaned` and `nepali-asr-datasets-v3` share the same
  four Parquet paths, sizes, and LFS SHA-256 digests: they represent one unique
  984,465,685-byte payload, not two additive corpora. The two 9,605-row variants
  have different LFS digests, so equal row counts are not treated as identity.
  Only the six cards were retrieved; all payloads remain unrequested and all
  six sources stay at zero hours. At that stage these decisions reduced the expanded
  unclassified queue to 25 sources / 488,789,877,413 bytes, and the checkpoint
  bound 901 unique evidence paths.
- The final four public tier-2 candidates are independently pinned and closed
  at zero hours. `lilgoose777/cc100-nepali-tts-shristi-encoded` contains 12,099
  rows of text and codec-token representations, and `Titung/nepali-tts-tagged`
  contains 10,000 rows of text, phonemes, acoustic-quality measurements, and
  augmentation tags; neither inventory contains standalone audio, so their
  Parquet payloads remain unrequested. The complete 75,254-byte
  `Oshara/nepali-tts-mos-results` CSV verifies 911 MOS ratings across five
  systems with no audio. The complete 58,648-byte
  `gam30/nepali-asr-test-set-all-noisy` Parquet verifies 726 unique relative
  WAV references, not embedded or repository-hosted audio; its card identifies
  the rows as a FLEURS-derived noisy test set and claims 2.28 referenced hours.
  At that stage these decisions left `64 + 3 + 27 + 21 = 115` repositories
  reconciled, reduced the unclassified queue to 21 sources /
  487,976,928,426 bytes, and bound 926 unique checkpoint evidence paths. All
  remaining unclassified sources were tier 3. No audio payload was downloaded
  and no hours were added.
- The cached credential subsequently resolved exact metadata for all 21 tier-3
  repositories without exposing its value. Only 17 revision-bound READMEs,
  each at most 7,423 bytes, were retrieved. Five repositories have missing or
  empty cards, nine have schema-only cards with no recording provenance, and
  `lilgoose777/cc100-nepali-tts-shristi-encoded-v2` contains codec tokens rather
  than queryable audio. The six substantive cards were audited separately:
  `voidash/nepali-asr-staging` is a mixed 251.78 GB staging workspace with
  10,347 loose audio files and 152 repeated package archives but no package-level
  rights or uniqueness contract; Sagarmatha V3 mixes 154.6 nonadditive
  OpenSLR54 hours with 111.1 claimed internal broadcast/podcast/studio hours
  lacking item-level rights; the 16.11-hour female corpus is explicitly derived
  from all 13 SLR54 parts; the 19.5-hour private read-voice corpus is entirely
  YouTube-derived without channel-owner permission or voice consent; the
  223-sentence OOV benchmark lacks a participant release bound to speaker_01;
  and the code-switch repository is a verified text-only sidecar. The final
  coverage is `64 + 3 + 48 + 0 = 115`, with an empty unclassified queue, 1,061
  unique checkpoint evidence paths, and zero new accepted hours. No audio,
  Parquet, archive, or model payload was downloaded during this tier-3 audit.
- `Titung/nepali-tts-slr54-female-5-15s` is pinned at revision
  `22b9a789b4fa9062660206283417684bc6aade4c`: four repository files /
  101,107,097 bytes. Only its 1,529-byte README was retrieved. The card claims
  564 female samples / about 0.97 hours after duration and confidence filtering,
  and explicitly declares `lilgoose777/nepali-tts-slr54-part-b` as its parent.
  That pinned parent remains `unknown_do_not_train` because its original
  recording source and rights evidence are absent. The child's CC BY 4.0 tag
  does not cure the parent recording-rights gap, and payload identity and prior
  disjointness are unproved. The source is therefore held at zero candidate,
  counted, and final-accepted hours without downloading its Parquet payload.
  At that earlier stage, typed checkpoint field
  `hf_expanded_discovery_coverage` exposed all 115 repositories and the ordered
  45-source audit queue while enforcing count, byte, revision, input-hash, and
  zero-hour reconciliation. The checkpoint then contained 776 evidence records
  with 776 unique paths, and 598 repository tests passed.
- `Aadarsh17/nepali-asr-dataset-public` is pinned at revision
  `32d5055501ef755f5ca52da297b58d03eafb3fa9`: 40 objects / 18,905,932,454
  bytes, including 34 LFS-pinned Arrow shards. Its 323-byte card claims 49,216
  `audio`/`text` rows but provides no license, recording provenance, duration,
  or speaker mapping. The cached credential can see repository metadata but a
  no-payload dry-run for a 263-byte state file returns 403. No Arrow or metadata
  Parquet payload was retrieved. Rights remain `unknown_do_not_train`, and
  candidate, counted, and final-accepted hours are zero.
- Most source-registry hours are gross discovery opportunity and have not
  passed retrieval, rights, transcript, quality, speaker, or dedupe gates.
- The pinned Hugging Face metadata audit found 74 repositories. Thirteen have
  declared license tags (30,489,130,165 repository bytes), but the v1 triage
  admits zero additive retrieval-ready sources: they are canonical
  derivatives, existing-v6 data, gated without reviewed evidence, or missing
  original recording provenance.

No blocker for one source is a blocker for independent provenance, tooling,
rights-clear source discovery, quality processing, or staged publication work.

### 2026-07-23 expanded Hugging Face revision refresh

- A fresh metadata-only run of the same ten expanded queries at 100 results per
  query completed without errors or retries and again found 115 repositories.
  Comparison with the authoritative 2026-07-19 discovery found no added or
  removed repositories and three changed records.
- `lilgoose7777/slr-combined-nepali-tts` and
  `lilgoose7777/slr-combined-nepali-tts2` retain their audited revisions and
  repository inventories, but Hugging Face now marks both repositories as
  manually gated. Their existing provenance holds are therefore strengthened
  by an access hold; no payload was requested and both remain zero-hour.
- `Oshara/nepali-tts-mos-results` advanced from revision
  `fa780e9ef05dd534da50bcfadc93585b95990730` to
  `dbe91a1e8d04d2ad79dae5651d73841cbe7ff820`. Its two-file inventory remains
  free of standalone audio. Under a 1 MiB ceiling, the complete 168,467-byte
  CSV was retrieved and digest-checked; it contains 2,041 MOS ratings across
  the same five systems, eight string columns, and no embedded audio. It is
  still evaluation metadata and contributes zero candidate, counted, or
  final-accepted hours.
- The rebuilt authoritative coverage binds the fresh discovery and updated
  triage at `64 + 3 + 48 + 0 = 115`, with no unclassified repositories. The
  independent drift-resolution audit verifies all three resolutions, including
  the exact Oshara re-audit, before allowing checkpoint refresh. This restores
  the authoritative revision boundary but does not add corpus hours.
- The final local verification passed 1,064 repository tests in 80.144 seconds
  and 110 focused Hugging Face/checkpoint tests. Promotion readiness v24 binds
  the updated refresh source, and the checkpoint contains 1,222 unique evidence
  paths while remaining at zero final-accepted hours and eight open external
  actions. No remote action or production promotion was performed.
